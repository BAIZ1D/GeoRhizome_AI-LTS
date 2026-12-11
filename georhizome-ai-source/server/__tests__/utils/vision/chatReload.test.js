const {
  ensureChatLlmAvailable,
  isConnectionError,
  resetForTests,
  VisionBusyError,
} = require("../../../utils/vision/chatReload");

const T0 = 1_000_000_000_000;

function makeEnv({ markerAgeS = null, llmUp = false, visionBusy = false } = {}) {
  const env = { now: T0, markerAgeS, llmUp, visionBusy, serves: [], health: 0 };
  const cfg = {
    "/config/app_config.json": JSON.stringify({
      vision: {
        busy_marker_path: "/m/vision.busy",
        busy_marker_stale_seconds: 60,
        base_url: "http://vision.test:8005",
      },
      llm: { cold_start_timeout_ms: 20000, health_cache_ms: 5000, model_name: "m.gguf" },
    }),
    "/config/active_models.json": JSON.stringify({
      generative: { model_id: "Q8_0-00001-of-00002.gguf", quant: "Q8_0" },
    }),
  };
  env.deps = {
    now: () => env.now,
    sleep: async (ms) => {
      env.now += ms;
    },
    fs: {
      readFileSync: (p) => {
        if (!(p in cfg)) throw new Error("ENOENT");
        return cfg[p];
      },
      statSync: (p) => {
        if (p !== "/m/vision.busy" || env.markerAgeS === null) throw new Error("ENOENT");
        return { mtimeMs: env.now - env.markerAgeS * 1000 };
      },
    },
    fetch: async (url, opts = {}) => {
      const json = (body, status = 200) => ({
        ok: status < 300,
        status,
        json: async () => body,
      });
      if (url.endsWith("/models")) {
        env.health += 1;
        if (!env.llmUp) throw new Error("fetch failed");
        return json({ data: [] });
      }
      if (url === "http://vision.test:8005/health")
        return json({ busy: env.visionBusy, loaded: env.visionBusy });
      if (url.endsWith("/hardware/serve")) {
        env.serves.push(JSON.parse(opts.body));
        env.llmUp = true; // the hub started it; the next health poll succeeds
        return json({ status: "ok" });
      }
      throw new Error("unexpected url " + url);
    },
  };
  return env;
}

beforeEach(() => {
  resetForTests();
  process.env.GENERIC_OPEN_AI_BASE_PATH = "http://llm.test:8003/v1";
  process.env.HARDWARE_SERVER_URL = "http://hub.test:8002";
  delete process.env.VISION_BASE_PATH;
});

describe("ensureChatLlmAvailable", () => {
  test("fresh busy marker -> JA/EN unavailable message, no reload", async () => {
    const env = makeEnv({ markerAgeS: 5 });
    const err = await ensureChatLlmAvailable(env.deps).catch((e) => e);
    expect(err).toBeInstanceOf(VisionBusyError);
    expect(err.message).toContain("画像理解の処理中のため");
    expect(err.message).toContain("temporarily unavailable");
    expect(env.serves).toHaveLength(0);
  });

  test("stale marker is ignored", async () => {
    const env = makeEnv({ markerAgeS: 600, llmUp: true });
    await expect(ensureChatLlmAvailable(env.deps)).resolves.toBeUndefined();
  });

  test("healthy LLM returns immediately, health result is cached", async () => {
    const env = makeEnv({ llmUp: true });
    await ensureChatLlmAvailable(env.deps);
    await ensureChatLlmAvailable(env.deps);
    expect(env.health).toBe(1);
    expect(env.serves).toHaveLength(0);
  });

  test("LLM down and vision service busy (marker invisible from container) -> busy error", async () => {
    const env = makeEnv({ visionBusy: true });
    await expect(ensureChatLlmAvailable(env.deps)).rejects.toBeInstanceOf(VisionBusyError);
    expect(env.serves).toHaveLength(0);
  });

  test("first chat after VLM unload triggers exactly one hardware serve, then waits", async () => {
    const env = makeEnv({ markerAgeS: 5 });
    await expect(ensureChatLlmAvailable(env.deps)).rejects.toBeInstanceOf(VisionBusyError);
    env.markerAgeS = null; // VLM unloaded, marker gone, :8003 still down
    await ensureChatLlmAvailable(env.deps);
    expect(env.serves).toEqual([
      { category: "generative", model_id: "Q8_0-00001-of-00002.gguf", quant: "Q8_0" },
    ]);
    await ensureChatLlmAvailable(env.deps); // already up
    expect(env.serves).toHaveLength(1);
  });

  test("concurrent callers share one reload (single-flight)", async () => {
    const env = makeEnv();
    await Promise.all([
      ensureChatLlmAvailable(env.deps),
      ensureChatLlmAvailable(env.deps),
      ensureChatLlmAvailable(env.deps),
    ]);
    expect(env.serves).toHaveLength(1);
  });

  test("cold start timeout surfaces a clear error", async () => {
    const env = makeEnv();
    const origFetch = env.deps.fetch;
    env.deps.fetch = async (url, opts) => {
      const r = await origFetch(url, opts);
      if (url.endsWith("/hardware/serve")) env.llmUp = false; // never becomes healthy
      return r;
    };
    await expect(ensureChatLlmAvailable(env.deps)).rejects.toThrow(/タイムアウト/);
  });

  test("hub failure is reported", async () => {
    const env = makeEnv();
    env.deps.fetch = async (url) => {
      if (url.endsWith("/models")) throw new Error("fetch failed");
      if (url.endsWith("/hardware/serve"))
        return { ok: true, status: 200, json: async () => ({ status: "error", error: "boom" }) };
      throw new Error("unexpected");
    };
    await expect(ensureChatLlmAvailable(env.deps)).rejects.toThrow(/boom/);
  });
});

describe("isConnectionError", () => {
  test("connection failures yes, HTTP answers no", () => {
    expect(isConnectionError(Object.assign(new Error("Connection error."), { name: "APIConnectionError" }))).toBe(true);
    expect(isConnectionError({ message: "x", cause: { code: "ECONNREFUSED" } })).toBe(true);
    expect(isConnectionError({ message: "bad request", status: 400 })).toBe(false);
    expect(isConnectionError(null)).toBe(false);
  });
});

describe("GenericOpenAiLLM hook", () => {
  test("connection error -> ensure -> retry once; healthy path never calls ensure", async () => {
    jest.resetModules();
    const ensure = jest.fn().mockResolvedValue(undefined);
    jest.doMock("../../../utils/vision/chatReload", () => ({
      ensureChatLlmAvailable: ensure,
      isConnectionError: jest.requireActual("../../../utils/vision/chatReload").isConnectionError,
    }));
    const { GenericOpenAiLLM } = (() => {
      const m = require("../../../utils/AiProviders/genericOpenAi");
      return { GenericOpenAiLLM: m.GenericOpenAiLLM || m };
    })();
    const llm = new GenericOpenAiLLM({ embedderEngine: "x" });
    const ok = {
      choices: [{ message: { content: "hi" } }],
      usage: { prompt_tokens: 1, completion_tokens: 1, total_tokens: 2 },
    };
    const create = jest.fn();
    llm.openai = { chat: { completions: { create } } };

    create.mockResolvedValueOnce(ok);
    await llm.getChatCompletion([{ role: "user", content: "q" }]);
    expect(ensure).not.toHaveBeenCalled();

    create
      .mockRejectedValueOnce(Object.assign(new Error("Connection error."), { name: "APIConnectionError" }))
      .mockResolvedValueOnce(ok);
    const res = await llm.getChatCompletion([{ role: "user", content: "q" }]);
    expect(ensure).toHaveBeenCalledTimes(1);
    expect(create).toHaveBeenCalledTimes(3);
    expect(res.textResponse).toContain("hi");

    ensure.mockRejectedValueOnce(new VisionBusyError());
    create.mockRejectedValueOnce(Object.assign(new Error("Connection error."), { name: "APIConnectionError" }));
    await expect(llm.getChatCompletion([{ role: "user", content: "q" }])).rejects.toThrow(/画像理解の処理中のため/);
    jest.dontMock("../../../utils/vision/chatReload");
  });
});
