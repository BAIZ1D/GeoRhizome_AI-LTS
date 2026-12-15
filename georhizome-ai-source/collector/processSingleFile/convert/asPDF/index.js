const path = require("path");
const fs = require("fs");
const { v4 } = require("uuid");
const {
  createdDate,
  trashFile,
  writeToServerDocuments,
} = require("../../../utils/files");
const { tokenizeString } = require("../../../utils/tokenizer");
const { default: slugify } = require("slugify");
const PDFLoader = require("./PDFLoader");
const OCRLoader = require("../../../utils/OCRLoader");
const { resolvePythonExecutable } = require("../../../utils/resolvePython");

// Overall timeout of the OCR pipeline when the VLM is on (phase 21). Order: env override,
// config/app_config.json vision.overall_timeout_ms (container /config first, then the repo
// config), documented fallback. Non-vision runs keep today's behaviour (no timeout).
const VISION_OVERALL_TIMEOUT_FALLBACK_MS = 900000;
const CONFIG_CANDIDATES = [
  "/config/app_config.json",
  path.resolve(__dirname, "../../../../../config/app_config.json"),
];

function resolveVisionTimeoutMs({
  env = process.env,
  candidates = CONFIG_CANDIDATES,
  readFile = (p) => fs.readFileSync(p, "utf8"),
} = {}) {
  const override = Number(env.VISION_OVERALL_TIMEOUT_MS);
  if (Number.isFinite(override) && override > 0) return override;
  for (const candidate of candidates) {
    try {
      const value = Number(
        JSON.parse(readFile(candidate))?.vision?.overall_timeout_ms
      );
      if (Number.isFinite(value) && value > 0) return value;
    } catch {
      // try the next location
    }
  }
  return VISION_OVERALL_TIMEOUT_FALLBACK_MS;
}

// options.vision = { enabled } is resolved by the server (plan 21-07); anything else is off.
function buildPipelineArgs(scriptPath, filePath, options = {}) {
  const on = options?.vision?.enabled === true;
  return [scriptPath, filePath, "--vision", on ? "on" : "off"];
}

async function asPdf({
  fullFilePath = "",
  filename = "",
  options = {},
  metadata = {},
}) {
  console.log(`-- Working ${filename} --`);

  let content = "";
  let docs = [];
  let parsedViaMarkItDown = false;
  let docAuthor = "no author found";
  let docDescription = "No description found.";

  try {
    const pythonPath = resolvePythonExecutable();
    const scriptPath = path.resolve(
      __dirname,
      "../../../utils/markitdown_ocr_pipeline.py"
    );
    const args = buildPipelineArgs(scriptPath, fullFilePath, options);
    const visionOn = args[3] === "on";
    console.log(
      `[asPDF] Attempting conversion via MarkItDown + Tesseract OCR Pipeline (vision ${args[3]}): ${scriptPath}`
    );
    const { execFile } = require("child_process");
    const util = require("util");
    const execFilePromise = util.promisify(execFile);
    const { stdout, stderr } = await execFilePromise(pythonPath, args, {
      maxBuffer: 1024 * 1024 * 200,
      ...(visionOn ? { timeout: resolveVisionTimeoutMs() } : {}),
    });
    // Surface pipeline diagnostics (per-page OCR errors, pass confidences) in collector logs.
    if (stderr && stderr.trim().length > 0)
      console.log(
        `[asPDF] OCR pipeline stderr:\n${stderr.trim().slice(0, 4000)}`
      );
    if (stdout && stdout.trim().length > 0) {
      content = stdout;
      parsedViaMarkItDown = true;
      docDescription =
        "Parsed via MarkItDown + Tesseract Japanese OCR Pipeline.";
      console.log(
        `[asPDF] MarkItDown + Tesseract Japanese OCR conversion successful.`
      );
    }
  } catch (error) {
    console.warn(
      `[asPDF] MarkItDown + Tesseract OCR pipeline failed. Falling back to native PDFLoader. Error: ${error.message}`
    );
  }

  if (!parsedViaMarkItDown) {
    const pdfLoader = new PDFLoader(fullFilePath, {
      splitPages: true,
    });
    docs = await pdfLoader.load();

    if (docs.length === 0) {
      console.log(
        `[asPDF] No text content found for ${filename}. Will attempt OCR parse.`
      );
      docs = await new OCRLoader({
        targetLanguages: options?.ocr?.langList,
      }).ocrPDF(fullFilePath);
    }

    const pageContent = [];
    for (const doc of docs) {
      console.log(
        `-- Parsing content from pg ${
          doc.metadata?.loc?.pageNumber || "unknown"
        } --`
      );
      if (!doc.pageContent || !doc.pageContent.length) continue;
      pageContent.push(doc.pageContent);
    }
    content = pageContent.join("");

    docAuthor = docs[0]?.metadata?.pdf?.info?.Creator || "no author found";
    docDescription =
      docs[0]?.metadata?.pdf?.info?.Title || "No description found.";
  }

  if (!content.trim().length) {
    console.error(`[asPDF] Resulting text content was empty for ${filename}.`);
    if (!options.absolutePath) trashFile(fullFilePath);
    return {
      success: false,
      reason: `No text content found in ${filename}.`,
      documents: [],
    };
  }

  const data = {
    id: v4(),
    url: "file://" + fullFilePath,
    title: metadata.title || filename,
    docAuthor: metadata.docAuthor || docAuthor,
    description: metadata.description || docDescription,
    docSource: metadata.docSource || "pdf file uploaded by the user.",
    chunkSource: metadata.chunkSource || "",
    published: createdDate(fullFilePath),
    wordCount: content.split(/\s+/).length,
    pageContent: content,
    token_count_estimate: tokenizeString(content),
    // D10: image-understanding flag used for this processing run.
    vision: { enabled: options?.vision?.enabled === true },
  };

  const safeFilename = `${slugify(filename)}-${data.id}`;
  const document = writeToServerDocuments({
    data,
    filename: safeFilename,
    options: { parseOnly: options.parseOnly },
  });

  // Also write a raw .md file for the user to keep
  try {
    const mdDestination = path.resolve(
      __dirname,
      "../../../../server/storage/documents/custom-documents",
      safeFilename + ".md"
    );
    fs.writeFileSync(mdDestination, content, "utf8");
    console.log(
      `[asPDF] Successfully wrote raw markdown export to: ${mdDestination}`
    );
  } catch (e) {
    console.error(`[asPDF] Failed to write raw markdown export: ${e.message}`);
  }

  if (!options.absolutePath) trashFile(fullFilePath);
  console.log(`[SUCCESS]: ${filename} converted & ready for embedding.\n`);
  return { success: true, reason: null, documents: [document] };
}

module.exports = asPdf;
module.exports.resolveVisionTimeoutMs = resolveVisionTimeoutMs;
module.exports.buildPipelineArgs = buildPipelineArgs;
