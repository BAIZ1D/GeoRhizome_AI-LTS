// Untranslated keys fall back to the English string.
const TRANSLATIONS = {
  onboarding: {
    home: {
      getStarted: "Začít",
      welcome: "Vítejte",
    },
    llm: {
      title: "Preferovaný LLM",
      description:
        "GeoRhizome AI může pracovat s mnoha poskytovateli LLM. Toto bude služba, která bude zpracovávat chatování.",
    },
    userSetup: {
      title: "Nastavení uživatele",
      description: "Nakonfigurujte svá uživatelská nastavení.",
      howManyUsers: "Kolik uživatelů bude používat tuto instanci?",
      justMe: "Jen já",
      myTeam: "Můj tým",
      instancePassword: "Heslo instance",
      setPassword: "Chcete nastavit heslo?",
      passwordReq: "Hesla musí mít alespoň 8 znaků.",
      passwordWarn:
        "Je důležité toto heslo uložit, protože neexistuje způsob obnovení.",
      adminUsername: "Uživatelské jméno správce",
      adminPassword: "Heslo správce",
      adminPasswordReq: "Hesla musí mít alespoň 8 znaků.",
      teamHint:
        "Ve výchozím nastavení budete jediným správcem. Po dokončení onboardingu můžete vytvářet a zvat další uživatele nebo správce. Neztrácejte své heslo, protože pouze správci mohou resetovat hesla.",
    },
    data: {
      title: "Zpracování dat a soukromí",
      description:
        "Jsme odhodláni být transparentní a dávat vám kontrolu nad vašimi osobními údaji.",
      settingsHint:
        "Tato nastavení lze kdykoliv znovu nakonfigurovat v nastavení.",
    },
    survey: {
      title: "Vítejte v GeoRhizome AI",
      description:
        "Pomozte nám vybudovat GeoRhizome AI pro vaše potřeby. Volitelné.",
      email: "Jaký je váš e-mail?",
      useCase: "K čemu budete GeoRhizome AI používat?",
      useCaseWork: "Pro práci",
      useCasePersonal: "Pro osobní použití",
      useCaseOther: "Jiné",
      comment: "Jak jste se o GeoRhizome AI dozvěděli?",
      commentPlaceholder:
        "Reddit, Twitter, GitHub, YouTube atd. - Dejte nám vědět, jak jste nás našli!",
      skip: "Přeskočit průzkum",
      thankYou: "Děkujeme za vaši zpětnou vazbu!",
    },
  },
  common: {
    "workspaces-name": "Název pracovního prostoru",
    selection: "Výběr modelu",
    saving: "Ukládání...",
    save: "Uložit změny",
    previous: "Předchozí stránka",
    next: "Další stránka",
    optional: "Volitelné",
    yes: "Ano",
    no: "Ne",
    search: "Hledat",
    username_requirements:
      "Uživatelské jméno musí mít 2–32 znaků, začínat malým písmenem a obsahovat pouze malá písmena, číslice, podtržítka, pomlčky a tečky.",
    on: "Na",
    none: "Žádné",
    stopped: "Zastaveno",
    loading: "Načítání",
    refresh: "Obnovit",
  },
  home: {
    welcome: "Vítejte",
    chooseWorkspace: "Vyberte pracovní prostor pro začátek chatu!",
    notAssigned:
      "V současné době nemáte přiřazen žádný pracovní prostor.\nKontaktujte svého správce o žádost o přístup k pracovnímu prostoru.",
    goToWorkspace: 'Přejít na "{{workspace}}"',
  },
  settings: {
    title: "Nastavení instance",
    invites: "Pozvánky",
    users: "Uživatelé",
    workspaces: "Pracovní prostory",
    "workspace-chats": "Chaty pracovních prostorů",
    customization: "Přizpůsobení",
    interface: "Předvolby rozhraní",
    branding: "Značení a bílé označení",
    chat: "Chat",
    "api-keys": "API pro vývojáře",
    llm: "LLM",
    transcription: "Přepis",
    embedder: "Embedding",
    "text-splitting": "Rozdělení textu a chunkování",
    "voice-speech": "Hlas a řeč",
    "vector-database": "Vektorová databáze",
    embeds: "Vložený chat",
    security: "Zabezpečení",
    "event-logs": "Protokoly událostí",
    privacy: "Soukromí a data",
    "ai-providers": "Poskytovatelé AI",
    "agent-skills": "Dovednosti agenta",
    admin: "Správce",
    tools: "Nástroje",
    "system-prompt-variables": "Proměnné systémové výzvy",
    "experimental-features": "Experimentální funkce",
    contact: "Kontaktovat podporu",
    "browser-extension": "Rozšíření prohlížeče",
    "mobile-app": "GeoRhizome AI Mobile",
    "community-hub": {
      title: "Centrální místo pro komunitu",
      trending: "Prozkoumejte aktuální trendy",
      "your-account": "Váš účet",
      "import-item": "Importovat položku",
    },
    channels: "Kanály",
    "available-channels": {
      telegram: "Telegram",
    },
    "scheduled-jobs": "Naplánované úlohy",
  },
  imageUnderstanding: {
    title: "Image understanding",
    description:
      "Read text in pictures and figures embedded in PDFs so they become searchable (scanned pages keep standard text recognition). Uploads will be slower.",
  },
  login: {
    "multi-user": {
      welcome: "Vítejte v",
      "placeholder-username": "Uživatelské jméno",
      "placeholder-password": "Heslo",
      login: "Přihlásit",
      validating: "Ověřování...",
      "forgot-pass": "Zapomněli jste heslo",
      reset: "Resetovat",
    },
    "sign-in": "Přihlaste se do svého {{appName}} účtu.",
    "password-reset": {
      title: "Reset hesla",
      description: "Níže uveďte potřebné informace pro resetování hesla.",
      "recovery-codes": "Záchranné kódy",
      "back-to-login": "Zpět k přihlášení",
    },
  },
  "main-page": {
    quickActions: {
      createAgent: "Vytvořte agenta",
      editWorkspace: "Upravit pracovní prostor",
      uploadDocument: "Nahrajte dokument",
    },
    greeting: "Jak vám mohu dnes pomoci?",
  },
  "new-workspace": {
    title: "Nový pracovní prostor",
    placeholder: "Můj pracovní prostor",
  },
  "workspaces—settings": {
    general: "Obecná nastavení",
    chat: "Nastavení chatu",
    vector: "Vektorová databáze",
    members: "Členové",
    agent: "Konfigurace agenta",
  },
  general: {
    vector: {
      title: "Počet vektorů",
      description: "Celkový počet vektorů ve vaší vektorové databázi.",
    },
    names: {
      description:
        "Tímto se změní pouze zobrazovaný název vašeho pracovního prostoru.",
    },
    message: {
      title: "Navrhované zprávy chatu",
      description:
        "Přizpůsobte zprávy, které budou navrhovány uživatelům vašeho pracovního prostoru.",
      add: "Přidat novou zprávu",
      save: "Uložit zprávy",
      heading: "Vysvětlit mi",
      body: "výhody GeoRhizome AI",
    },
    delete: {
      title: "Smazat pracovní prostor",
      description:
        "Smažte tento pracovní prostor a všechna jeho data. Toto smaže pracovní prostor pro všechny uživatele.",
      delete: "Smazat pracovní prostor",
      deleting: "Mazání pracovního prostoru...",
      "confirm-start": "Chystáte se smazat celý",
      "confirm-end":
        "pracovní prostor. Toto odstraní všechny vektorové embeddingy ve vaší vektorové databázi.\n\nPůvodní zdrojové soubory zůstanou nedotčeny. Tato akce je nevratná.",
    },
  },
  chat: {
    attachment: {
      vlmWorking:
        "Reading pictures and figures in the attachment... ({{current}}/{{total}} pages)",
    },
    llm: {
      title: "Poskytovatel LLM pracovního prostoru",
      description:
        "Konkrétní poskytovatel LLM a model, který bude použit pro tento pracovní prostor. Ve výchozím nastavení používá systémového poskytovatele LLM a nastavení.",
      search: "Hledat všechny poskytovatele LLM",
    },
    model: {
      title: "Chatovací model pracovního prostoru",
      description:
        "Konkrétní chatovací model, který bude použit pro tento pracovní prostor. Pokud je prázdné, použije se systémová preference LLM.",
    },
    mode: {
      title: "Režim chatu",
      chat: {
        title: "Chat",
        description:
          "bude poskytovat odpovědi založené na obecných znalostech LLM a kontextu dokumentu, který je k dispozici. Budete muset použít příkaz `@agent` pro použití nástrojů.",
      },
      query: {
        title: "Dotaz",
        description:
          "budou poskytovat odpovědi <b>pouze__, pokud je nalezen kontext dokumentu.</b>Budete muset použít příkaz @agent pro použití nástrojů.",
      },
      automatic: {
        description:
          "automaticky použije nástroje, pokud to podporují model a poskytovatel. <br />Pokud není podporováno nativní volání nástrojů, budete muset použít příkaz `@agent` pro použití nástrojů.",
        title: "Zástupce",
      },
    },
    history: {
      title: "Historie chatu",
      "desc-start":
        "Počet předchozích chatů, které budou zahrnuty do krátkodobé paměti odpovědi.",
      recommend: "Doporučeno 20. ",
      "desc-end":
        "Více než 45 pravděpodobně povede k trvalým selháním chatu v závislosti na velikosti zprávy.",
    },
    prompt: {
      title: "Systémová výzva",
      description:
        "Výzva, která bude použita v tomto pracovním prostoru. Definujte kontext a pokyny pro AI k vygenerování odpovědi. Měli byste poskytnout pečlivě vytvořenou výzvu, aby AI mohla generovat relevantní a přesnou odpověď.",
      history: {
        title: "Historie systémových výzev",
        clearAll: "Vymazat vše",
        noHistory: "Žádná historie systémových výzev není k dispozici",
        restore: "Obnovit",
        delete: "Smazat",
        publish: "Publikovat do komunitního centra",
        deleteConfirm: "Jste si jisti, že chcete smazat tuto položku historie?",
        clearAllConfirm:
          "Jste si jisti, že chcete vymazat celou historii? Tato akce nelze vrátit zpět.",
        expand: "Rozbalit",
      },
    },
    refusal: {
      title: "Odpověď na odmítnutí v režimu dotazu",
      "desc-start": "V režimu",
      query: "dotazu",
      "desc-end":
        "možná budete chtít vrátit vlastní odpověď na odmítnutí, pokud není nalezen kontext.",
      "tooltip-title": "Proč to vidím?",
      "tooltip-description":
        "Jste v režimu dotazu, který používá pouze informace z vašich dokumentů. Přepněte na režim chatu pro flexibilnější konverzace, nebo klikněte sem a navštivte naši dokumentaci pro další informace o režimech chatu.",
    },
    temperature: {
      title: "Teplota LLM",
      "desc-start":
        'Toto nastavení řídí, jak "kreativní" budou odpovědi vašeho LLM.',
      "desc-end":
        "Vyšší číslo znamená kreativnější. U některých modelů to může vést k nesourodým odpovědím při nastavení příliš vysoko.",
      hint: "Většina LLM má různé přijatelné rozsahy platných hodnot. Poradťe se se svým poskytovatelem LLM pro tyto informace.",
    },
  },
  "vector-workspace": {
    identifier: "Identifikátor vektorové databáze",
    snippets: {
      title: "Maximum kontextových úryvků",
      description:
        "Toto nastavení řídí maximální množství kontextových úryvků, které budou odeslány do LLM pro každý chat nebo dotaz.",
      recommend: "Doporučeno: 4",
    },
    doc: {
      title: "Práh podobnosti dokumentů",
      description:
        "Minimální skóre podobnosti požadované pro zdroj, aby byl považován za související s chatem. Vyšší číslo znamená, že zdroj musí být více podobný chatu.",
      zero: "Žádné omezení",
      low: "Nízké (skóre podobnosti ≥ .25)",
      medium: "Střední (skóre podobnosti ≥ .50)",
      high: "Vysoké (skóre podobnosti ≥ .75)",
    },
    reset: {
      reset: "Resetovat vektorovou databázi",
      resetting: "Mazání vektorů...",
      confirm:
        "Chystáte se resetovat vektorovou databázi tohoto pracovního prostoru. Toto odstraní všechny vektorové embeddingy, které jsou momentálně vloženy.\n\nPůvodní zdrojové soubory zůstanou nedotčeny. Tato akce je nevratná.",
      error: "Vektorovou databázi pracovního prostoru se nepodařilo resetovat!",
      success: "Vektorová databáze pracovního prostoru byla resetována!",
    },
  },
  agent: {
    "performance-warning":
      "Výkon LLM, které explicitně nepodporují volání nástrojů, je silně závislý na schopnostech a přesnosti modelu. Některé schopnosti mohou být omezené nebo nefunkční.",
    provider: {
      title: "Poskytovatel LLM agenta pracovního prostoru",
      description:
        "Konkrétní poskytovatel LLM a model, který bude použit pro @agenta agenta tohoto pracovního prostoru.",
    },
    mode: {
      chat: {
        title: "Chatovací model agenta pracovního prostoru",
        description:
          "Konkrétní chatovací model, který bude použit pro @agenta agenta tohoto pracovního prostoru.",
      },
      title: "Model agenta pracovního prostoru",
      description:
        "Konkrétní model LLM, který bude použit pro @agenta agenta tohoto pracovního prostoru.",
      wait: "-- čekání na modely --",
    },
    skill: {
      rag: {
        title: "RAG a dlouhodobá paměť",
        description:
          'Umožněte agentovi využívat vaše místní dokumenty k odpovědi na dotaz nebo požádejte agenta, aby si "zapamatoval" části obsahu pro dlouhodobé načítání.',
      },
      view: {
        title: "Zobrazit a shrnout dokumenty",
        description:
          "Umožněte agentovi vypsat a shrnout obsah souborů pracovního prostoru, které jsou momentálně vloženy.",
      },
      scrape: {
        title: "Stahovat webové stránky",
        description:
          "Umožněte agentovi navštěvovat a stahovat obsah webových stránek.",
      },
      generate: {
        title: "Generovat grafy",
        description:
          "Umožněte výchozímu agentovi generovat různé typy grafů z dat poskytnutých nebo uvedených v chatu.",
      },
      web: {
        title: "Živé webové vyhledávání a prohlížení",
        description:
          "Umožněte svému agentovi, aby prohledával internet a odpovídal na vaše otázky, propojením se poskytovatelem vyhledávacího servisu (SERP).",
      },
      sql: {
        title: "Připojení k databázi SQL",
        description:
          "Umožněte svému agentovi, aby mohl využívat SQL k zodpovězení vašich otázek, a to prostřednictvím připojení k různým poskytovatelům databází.",
      },
      default_skill:
        "Výchozí nastavení je, že tato schopnost je aktivní, ale můžete ji vypnout, pokud nechcete, aby ji mohl využít zástupce.",
      filesystem: {
        title: "Přístup k souborovému systému",
        description:
          "Umožněte svému zástupci, aby četl, zapisoval, vyhledával a spravoval soubory v určeném adresáři. Podporuje úpravu souborů, navigaci v adresářích a vyhledávání obsahu.",
        learnMore: "Zjistěte více o tom, jak tuto dovednost používat.",
        configuration: "Konfigurace",
        readActions: "Činnosti",
        writeActions: "Akce",
        warning:
          "Přístup k souborovému systému může být nebezpečný, protože může upravovat nebo mazat soubory. Před zapnutím funkce prosím nahlédněte do dokumentace <a>dokumentace</a>.",
        skills: {
          "read-text-file": {
            title: "Otevřít soubor",
            description:
              "Přečtěte obsah souborů (text, kód, PDF, obrázky atd.)",
          },
          "read-multiple-files": {
            title: "Přečtěte více souborů",
            description: "Přečtěte více souborů najednou",
          },
          "list-directory": {
            title: "Seznam adres",
            description: "Zobraz seznam souborů a adresářů v daném adresáři.",
          },
          "search-files": {
            title: "Hledat soubory",
            description: "Vyhledejte soubory podle názvu nebo obsahu",
          },
          "get-file-info": {
            title: "Získejte informace o souboru",
            description: "Získejte podrobné metadatumy o souborech.",
          },
          "edit-file": {
            title: "Upravit soubor",
            description:
              "Proveďte úpravy v textových souborech na základě řádků.",
          },
          "create-directory": {
            title: "Vytvořit adresář",
            description: "Vytvořte nové adresáře",
          },
          "move-file": {
            title: "Přejmenovat/přesunout soubor",
            description: "Přesun nebo přejmenování souborů a adresářů",
          },
          "copy-file": {
            title: "Zkopírovat soubor",
            description: "Zkopírujte soubory a adresáře",
          },
          "write-text-file": {
            title: "Vytvořte soubor s textem",
            description:
              "Vytvořte nové textové soubory nebo přepsáním existujících textových souborů.",
          },
        },
      },
      createFiles: {
        title: "Vytváření dokumentů",
        description:
          "Umožněte svému zástupci vytvářet soubory ve formátech jako PowerPoint prezentace, tabulky v Excelu, dokumenty ve formátu Word a soubory ve formátu PDF. Soubory lze stahovat přímo z chatu.",
        configuration: "Dostupné typy dokumentů",
        skills: {
          "create-text-file": {
            title: "Soubory v textovém formátu",
            description:
              "Vytvořte textové soubory s libovolným obsahem a příponou (např. .txt, .md, .json, .csv atd.)",
          },
          "create-pptx": {
            title: "Prezentace v PowerPointu",
            description:
              "Vytvořte nové prezentace v programu PowerPoint, včetně slidů, nadpisů a odrážek.",
          },
          "create-pdf": {
            title: "Dokumenty ve formátu PDF",
            description:
              "Vytvořte PDF dokumenty z Markdownu nebo jednoduchého textu s základním formátováním.",
          },
          "create-xlsx": {
            title: "Tabulky v programu Excel",
            description:
              "Vytvořte tabulkové dokumenty v programu Excel, které budou obsahovat listy a stylování.",
          },
          "create-docx": {
            title: "Dokumenty ve formátu Word",
            description:
              "Vytvořte dokumenty ve formátu Word s základním formátováním a stylováním.",
          },
        },
      },
      gmail: {
        title: "Připojení k GMail",
        description:
          "Umožněte svému agentovi, aby interagoval s Gmail – vyhledával e-maily, četl konverzace, vytvářel návrhy, posílal e-maily a spravoval vaši schránku. <a>Prostudujte dokumentaci</a>.",
        multiUserWarning:
          "Integrace s Gmailem není dostupná v režimu pro více uživatelů z bezpečnostních důvodů. Pro použití této funkce, prosím, deaktivujte režim pro více uživatelů.",
        configuration: "Konfigurace Gmailu",
        deploymentId: "ID nasazení",
        deploymentIdHelp:
          "Identifikátor nasazení z vaší webové aplikace Google Apps Script",
        apiKey: "Klíč API",
        apiKeyHelp:
          "Klíč API, který jste nakonfigurovali ve vaší instalaci Google Apps Script",
        configurationRequired:
          "Prosím, nakonfigurujte ID nasazení a klíč API, abyste aktivovali funkce pro Gmail.",
        configured: "Nastaveno",
        searchSkills: "Dovednosti pro vyhledávání...",
        noSkillsFound: "Žádný z nabízených profilů neodpovídá vašim kritériím.",
        categories: {
          search: {
            title: "Vyhledávání a čtení e-mailů",
            description: "Vyhledejte a čtěte e-maily z vaší schránky Gmail.",
          },
          drafts: {
            title: "Návrhy e-mailů",
            description: "Vytvářejte, upravujte a spravujte návrhy e-mailů.",
          },
          send: {
            title: "Odesílejte a odpovídejte na e-maily",
            description:
              "Odesílejte e-maily a okamžitě odpovídejte na diskuse.",
          },
          threads: {
            title: "Spravujte emailové vlákna",
            description:
              "Spravujte e-mailové vlákna – označte jako přečtené/ne přečtené, archivujte, vyhoďte",
          },
          account: {
            title: "Statistiky integrace",
            description:
              "Zobrazte statistiky poštovní schránky a informace o účtu.",
          },
        },
        skills: {
          search: {
            title: "Hledat e-maily",
            description: "Hledejte e-maily pomocí syntaxe dotazů v Gmailu",
          },
          readThread: {
            title: "Přečtěte si vlákno",
            description: "Přečtěte si kompletní řetězec e-mailů podle ID.",
          },
          createDraft: {
            title: "Vytvořit návrh",
            description: "Vytvořte nový návrh e-mailu",
          },
          createDraftReply: {
            title: "Vytvořit návrh odpovědi",
            description: "Vytvořte návrh odpovědi na existující téma.",
          },
          updateDraft: {
            title: "Aktualizovaná verze návrhu",
            description: "Aktualizujte existující návrh e-mailu",
          },
          getDraft: {
            title: "Získej návrh",
            description: "Získejte konkrétní verzi dokumentu podle jejího ID.",
          },
          listDrafts: {
            title: "Návrhy (seznam)",
            description: "Vypište všechny návrhy e-mailů.",
          },
          deleteDraft: {
            title: "Smazat návrh",
            description: "Smazat návrh e-mailu",
          },
          sendDraft: {
            title: "Odešlete návrh",
            description: "Odešlete existující návrh e-mailu",
          },
          sendEmail: {
            title: "Odeslat e-mail",
            description: "Odešlete e-mail co nejrychleji.",
          },
          replyToThread: {
            title: "Odpovědět na vlákno",
            description: "Odpovězte na e-mailovou diskuzi co nejdříve.",
          },
          markRead: {
            title: "Mark Read",
            description: "Označit vlákno jako přečtené",
          },
          markUnread: {
            title: "Označit jako nepročtené",
            description: "Označte vlákno jako nepročtené.",
          },
          moveToTrash: {
            title: "Přesun do koše",
            description: "Přesuňte vlákno do koše",
          },
          moveToArchive: {
            title: "Archiv",
            description: "Uložte vlákno do archivu",
          },
          moveToInbox: {
            title: "Přesun do schránky",
            description: "Přesuňte vlákno do schránky (účetní knihy)",
          },
          getMailboxStats: {
            title: "Statistiky poštovní schránky",
            description:
              "Získejte informace o počtu nečtených e-mailů a statistiky poštovní schránky.",
          },
          getInbox: {
            title: "Otevřít schránku",
            description:
              "Jednoduchý způsob, jak získat e-maily z vaší schránky Gmail.",
          },
        },
      },
      outlook: {
        title: "Připojení k Outlooku",
        description:
          "Umožněte svému agentovi interakci s Microsoft Outlook – vyhledávání e-mailů, čtení vláken, vytváření návrhů, odesílání e-mailů a správu vaší poštovní schránky prostřednictvím Microsoft Graph API. <a>Prostudujte dokumentaci</a>.",
        multiUserWarning:
          "Integrace s Outlookem není dostupná v režimu pro více uživatelů z důvodu bezpečnosti. Pro použití této funkce, prosím, deaktivujte režim pro více uživatelů.",
        configuration: "Konfigurace Outlooku",
        authType: "Typ účtu",
        authTypeHelp:
          "Vyberte, jaké typy účtů Microsoft mohou být ověřovány. Možnost „Všechny účty“ podporuje jak osobní, tak pracovní/školní účty. Možnost „Pouze osobní účty“ omezuje na osobní účty Microsoft. Možnost „Pouze organizace“ omezuje na pracovní/školní účty z konkrétního tenantu Azure AD.",
        authTypeCommon: "Všechny účty (osobní a pracovní/školní)",
        authTypeConsumers: "Pouze osobní účty Microsoft",
        authTypeOrganization: "Účty organizací (vyžaduje ID pronajímatele)",
        clientId: "Identifikátor klienta (ID aplikace)",
        clientIdHelp:
          "Identifikátor aplikace (klienta) z registrace vaší aplikace v Azure AD",
        tenantId: "Identifikátor (pro nájemce)",
        tenantIdHelp:
          "ID adresáře (uživatele) z registrace vaší aplikace v Azure AD. Je nutné pouze pro ověřování v rámci organizace.",
        clientSecret: "Tajný klíč klienta",
        clientSecretHelp:
          "Tajná hodnota klienta z registrace vaší aplikace v Azure AD",
        configurationRequired:
          "Prosím, nakonfigurujte ID klienta a tajný klíč, aby bylo možné využít funkce Outlook.",
        authRequired:
          "Nejprve si uložte své přihlašovací údaje, a poté se ověřte u společnosti Microsoft, abyste dokončili nastavení.",
        authenticateWithMicrosoft: "Ověřte se pomocí Microsoftu",
        authenticated: "Úspěšně jsem se ověřil pomocí Microsoft Outlook.",
        revokeAccess: "Odvolat přístup",
        configured: "Konfigurováno",
        searchSkills: "Dovednosti pro vyhledávání...",
        noSkillsFound: "Žádné výsledky neodpovídají vašemu vyhledávání.",
        categories: {
          search: {
            title: "Vyhledávání a čtení e-mailů",
            description:
              "Vyhledejte a čtěte e-maily ve vaší poštovní schránce Outlook.",
          },
          drafts: {
            title: "Návrhy e-mailů",
            description: "Vytvářejte, upravujte a spravujte návrhy e-mailů.",
          },
          send: {
            title: "Odesílejte e-maily",
            description:
              "Odešlete nové e-maily nebo okamžitě odpovězte na zprávy.",
          },
          account: {
            title: "Statistiky integrace",
            description:
              "Zobrazte statistiky poštovní schránky a informace o účtu.",
          },
        },
        skills: {
          getInbox: {
            title: "Otevřít schránku",
            description: "Získejte nejnovější e-maily z vaší schránky Outlook.",
          },
          search: {
            title: "Vyhledávání v e-mailech",
            description:
              "Hledejte e-maily pomocí syntaxe pro vyhledávání od Microsoftu",
          },
          readThread: {
            title: "Přečtěte si konverzaci",
            description: "Přečtěte si kompletní vedení e-mailové konverzace.",
          },
          createDraft: {
            title: "Vytvořit návrh",
            description:
              "Vytvořte nový návrh e-mailu nebo návrh odpovědi na stávající zprávu.",
          },
          updateDraft: {
            title: "Aktualizovaná verze návrhu",
            description: "Aktualizujte stávající návrh e-mailu",
          },
          listDrafts: {
            title: "Návrhy (seznam)",
            description: "Vypište všechny návrhy e-mailů.",
          },
          deleteDraft: {
            title: "Smazat návrh",
            description: "Smazat návrh e-mailu",
          },
          sendDraft: {
            title: "Ode mne návrh",
            description: "Odešlete existující návrh e-mailu",
          },
          sendEmail: {
            title: "Odešlete e-mail",
            description:
              "Odešlete nový e-mail nebo odpověď na stávající zprávu okamžitě.",
          },
          getMailboxStats: {
            title: "Statistiky poštovní schránky",
            description:
              "Získejte informace o počtu složek a statistiky poštovní schránky.",
          },
        },
      },
      googleCalendar: {
        title: "Připojení k kalendáři Google",
        description:
          "Umožněte svému agentovi interakci s Google Kalendářem – prohlížení kalendářů, získávání událostí, vytváření a aktualizaci událostí a správu potvrzení účasti. <a>Přečtěte si dokumentaci</a>.",
        multiUserWarning:
          "Integrace s Google Kalendářem není dostupná v režimu pro více uživatelů z důvodu bezpečnosti. Pro použití této funkce, prosím, deaktivujte režim pro více uživatelů.",
        configuration: "Konfigurace kalendáře Google",
        deploymentId: "ID nasazení",
        deploymentIdHelp:
          "ID nasazení z vaší webové aplikace Google Apps Script",
        apiKey: "Klíč API",
        apiKeyHelp:
          "Klíč API, který jste nakonfigurovali ve vaší instalaci Google Apps Script",
        configurationRequired:
          "Prosím, nakonfigurujte ID nasazení a API klíč, abyste mohli využívat funkce Google Kalendáře.",
        configured: "Konfigurováno",
        searchSkills: "Dovednosti pro vyhledávání...",
        noSkillsFound: "Žádné výsledky neodpovídají vašemu vyhledávání.",
        categories: {
          calendars: {
            title: "Kalendáře",
            description: "Zobrazte a spravujte své kalendáře Google.",
          },
          readEvents: {
            title: "Seznam událostí",
            description: "Zobrazte a vyhledejte události v kalendáři",
          },
          writeEvents: {
            title: "Vytvořit a aktualizovat události",
            description: "Vytvořte nové akce a upravte stávající.",
          },
          rsvp: {
            title: "Správa odpovědí na pozvánky",
            description: "Spravujte stav své odpovědi pro události",
          },
        },
        skills: {
          listCalendars: {
            title: "Kalendáře v seznamu",
            description:
              "Vypište všechny kalendáře, které vlastníte nebo máte aktivní předplatné.",
          },
          getCalendar: {
            title: "Získejte podrobné informace o kalendáři",
            description: "Získejte podrobné informace o konkrétním kalendáři.",
          },
          getEvent: {
            title: "Získejte informace o události",
            description: "Získejte podrobné informace o konkrétním události",
          },
          getEventsForDay: {
            title: "Získejte události pro daný den",
            description:
              "Získejte všechny události naplánované pro konkrétní den.",
          },
          getEvents: {
            title: "Zobrazit události (rozsah dat)",
            description: "Získejte události v definovaném časovém rozsahu",
          },
          getUpcomingEvents: {
            title: "Zobrazit nadcházející akce",
            description:
              "Najděte události pro dnešek, tento týden nebo tento měsíc pomocí jednoduchých klíčových slov.",
          },
          quickAdd: {
            title: "Rychlé přidání události",
            description:
              "Vytvořte událost z přirozeného jazyka (např. „Schůzka zítra ve 15:00“)",
          },
          createEvent: {
            title: "Vytvořit událost",
            description:
              "Vytvořte nový event s plnou kontrolou nad všemi jeho vlastnostmi.",
          },
          updateEvent: {
            title: "Aktualizace události",
            description: "Aktualizovat existující událost v kalendáři",
          },
          setMyStatus: {
            title: "Nastavit stav potvrzení účasti",
            description: "Přijmout, zamítnout nebo přijmout událost s rezervou",
          },
        },
      },
    },
    mcp: {
      title: "Servery společnosti MCP",
      "loading-from-config": "Načítání serverů MCP z konfiguračního souboru",
      "learn-more": "Zjistěte více o serverech MCP.",
      "no-servers-found": "Nebyl nalezen žádný server pro správu MCP.",
      "tool-warning":
        "Pro optimální výkon zvažte vypnutí nepoužívaných nástrojů, abyste ušetřili zdroje.",
      "stop-server": "Zastavte server MCP",
      "start-server": "Spustit server MCP",
      "delete-server": "Odstranit server MCP",
      "tool-count-warning":
        "Tento server pro správu chatů má povolené nástroje <b>{{count}}, které spotřebovávají kontext v každém chatu. </b> Zvažte vypnutí nepotřebných nástrojů, abyste ušetřili kontext.",
      "startup-command": "Příkaz pro spuštění",
      command: "Příkaz",
      arguments: "Argumenty",
      "not-running-warning":
        "Tento server pro správu MCP není aktivní – buď byl vypnut, nebo se při spuštění vyskytuje chyba.",
      "tool-call-arguments": "Argumenty pro volání nástroje",
      "tools-enabled": "nástroje jsou aktivovány",
    },
    settings: {
      title: "Nastavení dovedností agenta",
      "max-tool-calls": {
        title: "Maximální počet volání nástrojů na jednu odpověď",
        description:
          "Maximální počet nástrojů, které může agent spouštět v řetězci za účelem generování jedné odpovědi. To zabraňuje nekontrolovanému spouštění nástrojů a vytváření nekonečných smyček.",
      },
      "intelligent-skill-selection": {
        title: "Inteligentní výběr dovedností",
        "beta-badge": "Beta",
        description:
          "Umožněte použití libovolného počtu nástrojů a snížit využití tokenů až o 80 % pro každou dotaz — GeoRhizome AI automaticky vybírá vhodné dovednosti pro každou žádost.",
        "max-tools": {
          title: "Nástroje Max",
          description:
            "Maximální počet nástrojů, které lze vybrat pro každou dotaz. Doporučujeme nastavit tuto hodnotu na vyšší, pro modely s větším kontextem.",
        },
      },
    },
  },
  recorded: {
    title: "Chaty pracovních prostorů",
    description:
      "Toto jsou všechny zaznamenané chaty a zprávy, které odeslali uživatelé, seřazené podle data vytvoření.",
    export: "Exportovat",
    table: {
      id: "ID",
      by: "Odeslal",
      workspace: "Pracovní prostor",
      prompt: "Výzva",
      response: "Odpověď",
      at: "Odesláno v",
    },
  },
  customization: {
    interface: {
      title: "Předvolby rozhraní",
      description: "Nastavte své předvolby rozhraní pro GeoRhizome AI.",
    },
    branding: {
      title: "Značení a bílé označení",
      description:
        "Bílé označení instance GeoRhizome AI pomocí vlastního značení.",
    },
    chat: {
      title: "Chat",
      description: "Nastavte své předvolby chatu pro GeoRhizome AI.",
      auto_submit: {
        title: "Automatické odeslání hlasového vstupu",
        description: "Automaticky odeslat hlasový vstup po období ticha",
      },
      auto_speak: {
        title: "Automatické čtení odpovědí",
        description: "Automaticky číst odpovědi z AI",
      },
      spellcheck: {
        title: "Povolit kontrolu pravopisu",
        description:
          "Povolit nebo zakázat kontrolu pravopisu v poli vstupu chatu",
      },
    },
    items: {
      theme: {
        title: "Motiv",
        description: "Vyberte preferovaný barevný motiv pro aplikaci.",
      },
      "show-scrollbar": {
        title: "Zobrazit posuvník",
        description: "Povolit nebo zakázat posuvník v okně chatu.",
      },
      "support-email": {
        title: "E-mail podpory",
        description:
          "Nastavte e-mailovou adresu podpory, která má být přístupná uživatelům, když potřebují pomoc.",
      },
      "app-name": {
        title: "Název",
        description:
          "Nastavte název, který je zobrazen na přihlašovací stránce všem uživatelům.",
      },
      "display-language": {
        title: "Zobrazovací jazyk",
        description:
          "Vyberte preferovaný jazyk pro vykreslení rozhraní GeoRhizome AI - pokud jsou k dispozici překlady.",
      },
      logo: {
        title: "Logo značky",
        description:
          "Nahrajte své vlastní logo k zobrazení na všech stránkách.",
        add: "Přidat vlastní logo",
        recommended: "Doporučená velikost: 800 x 200",
        remove: "Odebrat",
        replace: "Nahradit",
      },
      "browser-appearance": {
        title: "Vzhled prohlížeče",
        description:
          "Přizpůsobte vzhled karty prohlížeče a názvu, když je aplikace otevřena.",
        tab: {
          title: "Název",
          description:
            "Nastavte vlastní název karty, když je aplikace otevřena v prohlížeči.",
        },
        favicon: {
          title: "Favicon",
          description: "Použít vlastní favicon pro kartu prohlížeče.",
        },
      },
      "sidebar-footer": {
        title: "Položky zápatí postranního panelu",
        description:
          "Přizpůsobte položky zápatí zobrazené na spodní části postranního panelu.",
        icon: "Ikona",
        link: "Odkaz",
      },
      "render-html": {
        title: "Vykreslit HTML v chatu",
        description:
          "Vykreslit HTML odpovědi v odpovědích asistenta.\nTo může vést k mnohem vyšší věrnosti kvality odpovědi, ale může také vést k potenciálním bezpečnostním rizikům.",
      },
    },
  },
  api: {
    title: "API klíče",
    description:
      "API klíče umožňují držiteli programově přistupovat a spravovat tuto instanci GeoRhizome AI.",
    link: "Přečíst dokumentaci API",
    generate: "Generovat nový API klíč",
    empty: "Nebyly nalezeny žádné API klíče",
    actions: "Akce",
    messages: {
      error: "Chyba: {{error}}",
    },
    modal: {
      title: "Vytvořit nový API klíč",
      cancel: "Zrušit",
      close: "Zavřít",
      create: "Vytvořit API klíč",
      helper:
        "Po vytvoření lze API klíč použít pro programový přístup k této instanci GeoRhizome AI a její správu.",
      name: {
        label: "Název",
        placeholder: "Produkční integrace",
        helper:
          "Volitelné. Použijte přívětivý název, abyste klíč později snadno rozpoznali.",
      },
    },
    row: {
      copy: "Kopírovat API klíč",
      copied: "Zkopírováno",
      unnamed: "--",
      deleteConfirm:
        "Opravdu chcete deaktivovat tento API klíč?\nPoté už nebude možné jej používat.\n\nTuto akci nelze vrátit zpět.",
    },
    table: {
      name: "Název",
      key: "API klíč",
      by: "Vytvořil",
      created: "Vytvořeno",
    },
  },
  llm: {
    title: "Preferovaný LLM",
    description:
      "Toto jsou přihlašovací údaje a nastavení pro vašeho preferovaného poskytovatele chatu a embeddingu LLM. Je důležité, aby tyto klíče byly aktuální a správné, jinak GeoRhizome AI nebude fungovat správně.",
    provider: "Poskytovatel LLM",
    providers: {
      azure_openai: {
        azure_service_endpoint: "Koncový bod služby Azure",
        api_key: "API klíč",
        chat_deployment_name: "Název nasazení chatu",
        chat_model_token_limit: "Limit tokenů chatovacího modelu",
        model_type: "Typ modelu",
        model_type_tooltip:
          "Pokud vaše nasazení používá model uvažování (o1, o1-mini, o3-mini atd.), nastavte to na 'Uvažování'. Jinak se vaše požadavky chatu mohou selhat.",
        default: "Výchozí",
        reasoning: "Uvažování",
      },
    },
  },
  transcription: {
    title: "Preferovaný model přepisu",
    description:
      "Toto jsou přihlašovací údaje a nastavení pro vašeho preferovaného poskytovatele modelu přepisu. Je důležité, aby tyto klíče byly aktuální a správné, jinak mediální soubory a audio nebudou přepisovány.",
    provider: "Poskytovatel přepisu",
    "warn-start":
      "Použití místního modelu whisper na strojích s omezenou RAM nebo CPU může zastavit GeoRhizome AI při zpracování mediálních souborů.",
    "warn-recommend": "Doporučujeme alespoň 2GB RAM a nahrávat soubory <10Mb.",
    "warn-end": "Vestavěný model se automaticky stáhne při prvním použití.",
  },
  embedding: {
    title: "Preferovaný embedding",
    "desc-start":
      "Při použití LLM, který nativně nepodporuje engine embeddingu - možná budete muset additionally uvést přihlašovací údaje pro embeddingování textu.",
    "desc-end":
      "Embedding je proces převodu textu na vektory. Tyto přihlašovací údaje jsou nutné k převodu vašich souborů a výzev do formátu, který GeoRhizome AI může použít ke zpracování.",
    provider: {
      title: "Poskytovatel embeddingu",
    },
  },
  text: {
    title: "Předvolby rozdělení a chunkování textu",
    "desc-start":
      "Někdy můžete chtít změnit výchozí způsob, jakým jsou nové dokumenty děleny a chunkovány před vložením do vaší vektorové databáze.",
    "desc-end":
      "Měli byste toto nastavení měnit pouze tehdy, pokud rozumíte, jak funguje rozdělení textu a jeho vedlejší účinky.",
    size: {
      title: "Velikost chunku textu",
      description:
        "Toto je maximální délka znaků, která může být přítomna v jednom vektoru.",
      recommend: "Maximální délka embeddingového modelu je",
    },
    overlap: {
      title: "Překrytí chunků textu",
      description:
        "Toto je maximální překrytí znaků, ke které dochází během chunkování mezi dvěma sousedními chunky textu.",
    },
  },
  vector: {
    title: "Vektorová databáze",
    description:
      "Toto jsou přihlašovací údaje a nastavení, jak bude vaše instance GeoRhizome AI fungovat. Je důležité, aby tyto klíče byly aktuální a správné.",
    provider: {
      title: "Poskytovatel vektorové databáze",
      description: "Pro LanceDB není potřeba žádná konfigurace.",
    },
  },
  embeddable: {
    title: "Vložitelné widgety chatu",
    description:
      "Vložitelné widgety chatu jsou veřejně orientovaná rozhraní chatu spojená s jedním pracovním prostorem. Tyto vám umožňují vytvářet pracovní prostory, které pak můžete zveřejnit světu.",
    create: "Vytvořit vložení",
    table: {
      workspace: "Pracovní prostor",
      chats: "Odeslané chaty",
      active: "Aktivní domény",
      created: "Vytvořeno",
    },
  },
  "embed-chats": {
    title: "Historie vložených chatů",
    export: "Exportovat",
    description:
      "Toto jsou všechny zaznamenané chaty a zprávy z jakéhokoli vložení, které jste zveřejnili.",
    table: {
      embed: "Vložení",
      sender: "Odesílatel",
      message: "Zpráva",
      response: "Odpověď",
      at: "Odesláno v",
    },
  },
  security: {
    title: "Zabezpečení",
    multiuser: {
      title: "Režim více uživatelů",
      description:
        "Nastavte svou instanci pro podporu týmu aktivováním režimu více uživatelů.",
      enable: {
        "is-enable": "Režim více uživatelů je povolen",
        enable: "Povolit režim více uživatelů",
        description:
          "Ve výchozím nastavení budete jediným správcem. Jako správce budete muset vytvářet účty pro všechny nové uživatele nebo správce. Neztrácejte své heslo, protože pouze uživatel typu správce může resetovat hesla.",
        username: "Uživatelské jméno účtu správce",
        password: "Heslo účtu správce",
      },
    },
    password: {
      title: "Ochrana heslem",
      description:
        "Chraňte svou instanci GeoRhizome AI heslem. Pokud zapomenete, neexistuje způsob obnovení, proto se ujistěte, že heslo uložíte.",
      "password-label": "Heslo instance",
    },
  },
  event: {
    title: "Protokoly událostí",
    description:
      "Zobrazit všechny akce a události probíhající na této instanci pro sledování.",
    clear: "Vymazat protokoly událostí",
    table: {
      type: "Typ události",
      user: "Uživatel",
      occurred: "Nastalo v",
    },
  },
  privacy: {
    title: "Soukromí a zpracování dat",
    description:
      "Toto je vaše konfigurace, jak připojené třetí strany a GeoRhizome AI zpracovávají vaše data.",
    anonymous: "Anonymní telemetrie je povolena",
  },
  connectors: {
    "search-placeholder": "Hledat datové konektory",
    "no-connectors": "Nebyly nalezeny žádné datové konektory.",
    obsidian: {
      vault_location: "Umístění trezoru",
      vault_description:
        "Vyberte složku trezoru Obsidian pro import všech poznámek a jejich spojení.",
      selected_files: "Nalezeno {{count}} souborů markdown",
      importing: "Importování trezoru...",
      import_vault: "Importovat trezor",
      processing_time:
        "To může chvíli trvat v závislosti na velikosti vašeho trezoru.",
      vault_warning:
        "Aby se předešlo konfliktům, ujistěte se, že váš trezor Obsidian není momentálně otevřen.",
    },
    github: {
      name: "Úložiště GitHub",
      description:
        "Importovat celé veřejné nebo soukromé úložiště GitHub jedním kliknutím.",
      URL: "URL úložiště GitHub",
      URL_explained: "URL úložiště GitHub, které chcete sbírat.",
      token: "Přístupový token GitHub",
      optional: "volitelné",
      token_explained: "Přístupový token pro prevenci omezení rychlosti.",
      token_explained_start: "Bez ",
      token_explained_link1: "Osobního přístupového tokenu",
      token_explained_middle:
        ", API GitHub může omezit počet souborů, které lze sbírat kvůli limitům rychlosti. Můžete ",
      token_explained_link2: "vytvořit dočasný přístupový token",
      token_explained_end: " k vyhnutí se tomuto problému.",
      ignores: "Ignorované soubory",
      git_ignore:
        "Seznam ve formátu .gitignore k ignorování specifických souborů během sbírání. Stiskněte Enter po každé položce, kterou chcete uložit.",
      task_explained:
        "Po dokončení budou všechny soubory k dispozici pro vložení do pracovních prostorů ve výběru dokumentů.",
      branch: "Větev, ze které chcete sbírat soubory",
      branch_loading: "-- načítání dostupných větví --",
      branch_explained: "Větev, ze které chcete sbírat soubory.",
      token_information:
        "Bez vyplnění <b>Přístupového tokenu GitHub</b> bude tento datový konektor schopen sbírat pouze <b>nejvyšší úrovňové</b> soubory úložiště kvůli omezením veřejného API GitHub.",
      token_personal:
        "Získejte bezplatný osobní přístupový token s účtem GitHub zde.",
    },
    gitlab: {
      name: "Úložiště GitLab",
      description:
        "Importovat celé veřejné nebo soukromé úložiště GitLab jedním kliknutím.",
      URL: "URL úložiště GitLab",
      URL_explained: "URL úložiště GitLab, které chcete sbírat.",
      token: "Přístupový token GitLab",
      optional: "volitelné",
      token_description: "Vyberte další entity k načtení z API GitLab.",
      token_explained_start: "Bez ",
      token_explained_link1: "Osobního přístupového tokenu",
      token_explained_middle:
        ", API GitLab může omezit počet souborů, které lze sbírat kvůli limitům rychlosti. Můžete ",
      token_explained_link2: "vytvořit dočasný přístupový token",
      token_explained_end: " k vyhnutí se tomuto problému.",
      fetch_issues: "Načíst problémy jako dokumenty",
      ignores: "Ignorované soubory",
      git_ignore:
        "Seznam ve formátu .gitignore k ignorování specifických souborů během sbírání. Stiskněte Enter po každé položce, kterou chcete uložit.",
      task_explained:
        "Po dokončení budou všechny soubory k dispozici pro vložení do pracovních prostorů ve výběru dokumentů.",
      branch: "Větev, ze které chcete sbírat soubory",
      branch_loading: "-- načítání dostupných větví --",
      branch_explained: "Větev, ze které chcete sbírat soubory.",
      token_information:
        "Bez vyplnění <b>Přístupového tokenu GitLab</b> bude tento datový konektor schopen sbírat pouze <b>nejvyšší úrovňové</b> soubory úložiště kvůli omezením veřejného API GitLab.",
      token_personal:
        "Získejte bezplatný osobní přístupový token s účtem GitLab zde.",
    },
    youtube: {
      name: "Přepis YouTube",
      description: "Importovat přepis celého videa YouTube z odkazu.",
      URL: "URL videa YouTube",
      URL_explained_start:
        "Zadejte URL jakéhokoli videa YouTube pro stažení jeho přepisu. Video musí mít ",
      URL_explained_link: "uzavřené titulky",
      URL_explained_end: " k dispozici.",
      task_explained:
        "Po dokončení bude přepis k dispozici pro vložení do pracovních prostorů ve výběru dokumentů.",
    },
    "website-depth": {
      name: "Hromadný stahovač odkazů",
      description:
        "Stáhnout webovou stránku a její pododkazy až do určité hloubky.",
      URL: "URL webové stránky",
      URL_explained: "URL webové stránky, kterou chcete stáhnout.",
      depth: "Hloubka stahování",
      depth_explained:
        "Toto je počet pododkazů, které má pracovník následovat z původní URL.",
      max_pages: "Maximum stránek",
      max_pages_explained: "Maximální počet odkazů ke stažení.",
      task_explained:
        "Po dokončení bude veškerý stažený obsah k dispozici pro vložení do pracovních prostorů ve výběru dokumentů.",
    },
    confluence: {
      name: "Confluence",
      description: "Importovat celou stránku Confluence jedním kliknutím.",
      deployment_type: "Typ nasazení Confluence",
      deployment_type_explained:
        "Určete, zda je vaše instance Conference hostována na cloudu Atlassian nebo sama hostovaná.",
      base_url: "Základní URL Confluence",
      base_url_explained: "Toto je základní URL vašeho prostoru Confluence.",
      space_key: "Klíč prostoru Confluence",
      space_key_explained:
        "Toto je klíč prostoru vaší instance Confluence, který bude použit. Obvykle začíná s ~",
      username: "Uživatelské jméno Confluence",
      username_explained: "Vaše uživatelské jméno Confluence",
      auth_type: "Typ ověření Confluence",
      auth_type_explained:
        "Vyberte typ ověření, který chcete použít pro přístup ke svým stránkám Confluence.",
      auth_type_username: "Uživatelské jméno a přístupový token",
      auth_type_personal: "Osobní přístupový token",
      token: "Přístupový token Confluence",
      token_explained_start:
        "Musíte poskytnout přístupový token pro ověření. Můžete vygenerovat přístupový token",
      token_explained_link: "zde",
      token_desc: "Přístupový token pro ověření",
      pat_token: "Osobní přístupový token Confluence",
      pat_token_explained: "Váš osobní přístupový token Confluence.",
      bypass_ssl: "Obejití ověření certifikátu SSL",
      bypass_ssl_explained:
        "Povolte tuto možnost k obejití ověření certifikátu SSL pro samo-hostované instance Confluence s vlastnoručně podepsaným certifikátem",
      task_explained:
        "Po dokončení bude obsah stránky k dispozici pro vložení do pracovních prostorů ve výběru dokumentů.",
    },
    manage: {
      documents: "Dokumenty",
      "data-connectors": "Datové konektory",
      "desktop-only":
        "Úprava těchto nastavení je k dispozici pouze na stolním zařízení. Chcete-li pokračovat, přístupujte na tuto stránku na svém stolním počítači.",
      dismiss: "Odmítnout",
      editing: "Úprava",
    },
    directory: {
      "my-documents": "Mé dokumenty",
      "new-folder": "Nová složka",
      "search-document": "Hledat dokument",
      "no-documents": "Žádné dokumenty",
      "move-workspace": "Přesunout do pracovního prostoru",
      "delete-confirmation":
        "Jste si jisti, že chcete smazat tyto soubory a složky?\nToto odstraní soubory ze systému a automaticky je odstraní ze všech existujících pracovních prostorů.\nTato akce je nevratná.",
      "removing-message":
        "Odstraňování {{count}} dokumentů a {{folderCount}} složek. Prosím čekejte.",
      "move-success": "Úspěšně přesunuto {{count}} dokumentů.",
      no_docs: "Žádné dokumenty",
      select_all: "Vybrat vše",
      deselect_all: "Zrušit výběr všeho",
      remove_selected: "Odebrat vybrané",
      save_embed: "Uložit a vložit",
      "total-documents_one": "{{count}} dokument",
      "total-documents_other": "{{count}} dokumenty",
    },
    upload: {
      "processor-offline": "Procesor dokumentů nedostupný",
      "processor-offline-desc":
        "Nemůžeme nahrát vaše soubory právě teď, protože procesor dokumentů je offline. Zkuste to prosím později.",
      "click-upload": "Klikněte pro nahrání nebo přetažení a upuštění",
      "file-types":
        "podporuje textové soubory, csv, tabulky, zvukové soubory a další!",
      "or-submit-link": "nebo odeslat odkaz",
      "placeholder-link": "https://example.com",
      fetching: "Načítání...",
      "fetch-website": "Stáhnout webovou stránku",
      "privacy-notice":
        "Tyto soubory budou nahrány na procesor dokumentů běžící na této instanci GeoRhizome AI. Tyto soubory nejsou odesílány nebo sdíleny s třetí stranou.",
    },
    pinning: {
      what_pinning: "Co je připínání dokumentů?",
      pin_explained_block1:
        "Když <b>připnete</b> dokument v GeoRhizome AI, vložíme celý obsah dokumentu do vašeho okna výzvy, aby ho LLM plně pochopil.",
      pin_explained_block2:
        "To funguje nejlépe s <b>modely s velkým kontextem</b> nebo malými soubory, které jsou kritické pro jejich znalostní základ.",
      pin_explained_block3:
        "Pokud nedostáváte odpovědi, které si přejete od GeoRhizome AI ve výchozím nastavení, pak připínání je skvělý způsob získání kvalitnějších odpovědí jedním kliknutím.",
      accept: "OK, rozumím",
    },
    watching: {
      what_watching: "Co dělá sledování dokumentu?",
      watch_explained_block1:
        "Když <b>sledujete</b> dokument v GeoRhizome AI, <i>automaticky</i> synchronizujeme obsah dokumentu z jeho původního zdroje v pravidelných intervalech. Tím se automaticky aktualizuje obsah v každém pracovním prostoru, kde je tento soubor spravován.",
      watch_explained_block2:
        "Tato funkce v současné době podporuje onlineový obsah a nebude k dispozici pro ručně nahrané dokumenty.",
      watch_explained_block3_start:
        "Můžete spravovat, které dokumenty jsou sledovány z ",
      watch_explained_block3_link: "Správce souborů",
      watch_explained_block3_end: " zobrazení správce.",
      accept: "OK, rozumím",
    },
  },
  chat_window: {
    attachments_processing: "Přílohy se zpracovávají. Prosím čekejte...",
    send_message: "Odeslat zprávu",
    attach_file: "Přiložit soubor k tomuto chatu",
    text_size: "Změnit velikost textu.",
    microphone: "Mluvit svou výzvu.",
    send: "Odeslat zprávu výzvy do pracovního prostoru",
    tts_speak_message: "TTS Číst zprávu",
    copy: "Kopírovat",
    regenerate: "Regenerovat",
    regenerate_response: "Regenerovat odpověď",
    good_response: "Dobrá odpověď",
    more_actions: "Další akce",
    fork: "Rozdělit",
    delete: "Smazat",
    cancel: "Zrušit",
    edit_prompt: "Upravit výzvu",
    edit_response: "Upravit odpověď",
    preset_reset_description: "Vymazat historii chatu a začít nový chat",
    add_new_preset: " Přidat novou předvolbu",
    command: "Příkaz",
    your_command: "váš-příkaz",
    placeholder_prompt: "Toto je obsah, který bude vložen před vaší výzvou.",
    description: "Popis",
    placeholder_description: "Odpovídá básní o LLM.",
    save: "Uložit",
    small: "Malé",
    normal: "Normální",
    large: "Velké",
    workspace_llm_manager: {
      search: "Hledat poskytovatele LLM",
      loading_workspace_settings: "Načítání nastavení pracovního prostoru...",
      available_models: "Dostupné modely pro {{provider}}",
      available_models_description:
        "Vyberte model k použití pro tento pracovní prostor.",
      save: "Použít tento model",
      saving: "Nastavování modelu jako výchozího pro pracovní prostor...",
      missing_credentials: "Tomuto poskytovateli chybí přihlašovací údaje!",
      missing_credentials_description:
        "Klikněte pro nastavení přihlašovacích údajů",
    },
    submit: "Odeslat",
    edit_info_user:
      "„Odeslat“ znovu vygeneruje odpověď od AI. „Uložit“ aktualizuje pouze vaši zprávu.",
    edit_info_assistant: "Vaše změny budou uloženy přímo v tomto odpovědi.",
    see_less: "Zobrazit méně",
    see_more: "Více",
    tools: "Nářadí",
    text_size_label: "Velikost písma",
    select_model: "Vyberte model",
    sources: "Zdroje",
    document: "Dokument",
    similarity_match: "zápas",
    source_count_one: "{{count}} – odkaz",
    source_count_other: "{{count}} – odkazy",
    preset_exit_description: "Zastavte aktuální relaci s agentem",
    add_new: "Přidat nové",
    edit: "Upravit",
    publish: "Publikovat",
    stop_generating: "Zastavte generování odpovědi",
    slash_commands: "Příkazy v řádku",
    agent_skills: "Dovednosti agenta",
    manage_agent_skills: "Řízení dovedností agentů",
    agent_skills_disabled_in_session:
      "Není možné upravovat dovednosti během aktivního sezení s agentem. Nejprve použijte příkaz `/exit` pro ukončení sezení.",
    start_agent_session: "Spustit relaci s agentem",
    use_agent_session_to_use_tools:
      "Můžete využít nástroje v chatu spuštěním sezení s agentem pomocí příkazu '@agent' na začátku vašeho vstupu.",
    agent_invocation: {
      model_wants_to_call: "Model chce zavolat",
      approve: "Schválit",
      reject: "Zamítnout",
      always_allow: "Vždy dbejte na to, aby {{skillName}}",
      tool_call_was_approved: "Žádost o použití nástroje byla schválena.",
      tool_call_was_rejected: "Žádost o použití nástroje byla zamítnuta.",
    },
    custom_skills: "Vlastní dovednosti",
    agent_flows: "Toky agentů",
    no_tools_found: "Nebyla nalezena žádná odpovídající nářadí.",
    loading_mcp_servers: "Načítají se servery pro MCP...",
    app_integrations: "Integrace aplikací",
    sub_skills: "Specifické dovednosti",
    preset_search_description: "Search the web and internet in real-time",
    start_web_search: "Search the web (@search)",
  },
  profile_settings: {
    edit_account: "Upravit účet",
    profile_picture: "Profilový obrázek",
    remove_profile_picture: "Odebrat profilový obrázek",
    username: "Uživatelské jméno",
    new_password: "Nové heslo",
    password_description: "Heslo musí mít délku alespoň 8 znaků",
    cancel: "Zrušit",
    update_account: "Aktualizovat účet",
    theme: "Preferovaný motiv",
    language: "Preferovaný jazyk",
    failed_upload: "Nepodařilo se nahrát profilový obrázek: {{error}}",
    upload_success: "Profilový obrázek nahrán.",
    failed_remove: "Nepodařilo se odebrat profilový obrázek: {{error}}",
    profile_updated: "Profil aktualizován.",
    failed_update_user: "Nepodařilo se aktualizovat uživatele: {{error}}",
    account: "Účet",
    support: "Podpora",
    signout: "Odhlásit",
  },
  "keyboard-shortcuts": {
    title: "Klávesové zkratky",
    shortcuts: {
      settings: "Otevřít nastavení",
      workspaceSettings: "Otevřít nastavení aktuálního pracovního prostoru",
      home: "Přejít domů",
      workspaces: "Spravovat pracovní prostory",
      apiKeys: "Nastavení API klíčů",
      llmPreferences: "Preference LLM",
      chatSettings: "Nastavení chatu",
      help: "Zobrazit nápovědu klávesových zkratek",
      showLLMSelector: "Zobrazit výběr LLM pracovního prostoru",
    },
  },
  community_hub: {
    publish: {
      system_prompt: {
        success_title: "Úspěch!",
        success_description:
          "Vaše systémová výzva byla publikována do komunitního centra!",
        success_thank_you: "Děkujeme za sdílení s komunitou!",
        view_on_hub: "Zobrazit v komunitním centru",
        modal_title: "Publikovat systémovou výzvu",
        name_label: "Název",
        name_description: "Toto je zobrazovaný název vaší systémové výzvy.",
        name_placeholder: "Moje systémová výzva",
        description_label: "Popis",
        description_description:
          "Toto je popis vaší systémové výzvy. Použijte k popisu účelu vaší systémové výzvy.",
        tags_label: "Štítky",
        tags_description:
          "Štítky slouží k označení vaší systémové výzvy pro snadnější vyhledávání. Můžete přidat více štítků. Max 5 štítků. Max 20 znaků na štítek.",
        tags_placeholder: "Zadejte a stiskněte Enter pro přidání štítků",
        visibility_label: "Viditelnost",
        public_description: "Veřejné systémové výzvy jsou viditelné všem.",
        private_description:
          "Soukromé systémové výzvy jsou viditelné pouze vám.",
        publish_button: "Publikovat do komunitního centra",
        submitting: "Publikování...",
        prompt_label: "Výzva",
        prompt_description:
          "Toto je skutečná systémová výzva, která bude použita k vedení LLM.",
        prompt_placeholder: "Zadejte svou systémovou výzvu zde...",
      },
      agent_flow: {
        success_title: "Úspěch!",
        success_description:
          "Váš tok agenta byl publikován do komunitního centra!",
        success_thank_you: "Děkujeme za sdílení s komunitou!",
        view_on_hub: "Zobrazit v komunitním centru",
        modal_title: "Publikovat tok agenta",
        name_label: "Název",
        name_description: "Toto je zobrazovaný název vašeho toku agenta.",
        name_placeholder: "Můj tok agenta",
        description_label: "Popis",
        description_description:
          "Toto je popis vašeho toku agenta. Použijte k popisu účelu vašeho toku agenta.",
        tags_label: "Štítky",
        tags_description:
          "Štítky slouží k označení vašeho toku agenta pro snadnější vyhledávání. Můžete přidat více štítků. Max 5 štítků. Max 20 znaků na štítek.",
        tags_placeholder: "Zadejte a stiskněte Enter pro přidání štítků",
        visibility_label: "Viditelnost",
        submitting: "Publikování...",
        submit: "Publikovat do komunitního centra",
        privacy_note:
          "Toky agentů jsou vždy nahrávány jako soukromé pro ochranu jakýchkoli citlivých dat. Viditelnost můžete změnit v komunitním centru po publikování. Prosím ověřte, že váš tok neobsahuje žádné citlivé nebo soukromé informace před publikováním.",
      },
      slash_command: {
        success_title: "Úspěch!",
        success_description:
          "Váš lomítkový příkaz byl publikován do komunitního centra!",
        success_thank_you: "Děkujeme za sdílení s komunitou!",
        view_on_hub: "Zobrazit v komunitním centru",
        modal_title: "Publikovat lomítkový příkaz",
        name_label: "Název",
        name_description:
          "Toto je zobrazovaný název vašeho lomítkového příkazu.",
        name_placeholder: "Můj lomítkový příkaz",
        description_label: "Popis",
        description_description:
          "Toto je popis vašeho lomítkového příkazu. Použijte k popisu účelu vašeho lomítkového příkazu.",
        tags_label: "Štítky",
        tags_description:
          "Štítky slouží k označení vašeho lomítkového příkazu pro snadnější vyhledávání. Můžete přidat více štítků. Max 5 štítků. Max 20 znaků na štítek.",
        tags_placeholder: "Zadejte a stiskněte Enter pro přidání štítků",
        visibility_label: "Viditelnost",
        public_description: "Veřejné lomítkové příkazy jsou viditelné všem.",
        private_description:
          "Soukromé lomítkové příkazy jsou viditelné pouze vám.",
        publish_button: "Publikovat do komunitního centra",
        submitting: "Publikování...",
        prompt_label: "Výzva",
        prompt_description:
          "Toto je výzva, která bude použita při spuštění lomítkového příkazu.",
        prompt_placeholder: "Zadejte svou výzvu zde...",
      },
      generic: {
        unauthenticated: {
          title: "Vyžadováno ověření",
          description:
            "Musíte se ověřit pomocí komunitního centra GeoRhizome AI před publikováním položek.",
          button: "Připojit se ke komunitnímu centru",
        },
      },
    },
  },
  telegram: {
    title: "Bot pro Telegram",
    description:
      "Propojte svůj instance GeoRhizome AI s aplikací Telegram, abyste mohli komunikovat se svými pracovními prostory odkudkoli.",
    setup: {
      step1: {
        title: "Krok 1: Vytvořte svého Telegramového robota",
        description:
          "Otevřete aplikaci @BotFather na Telegramu, odešlete příkaz `/newbot` na adresu <code>@BotFather</code>, postupujte podle pokynů a zkopírujte API token.",
        "open-botfather": "Spusťte BotFather",
        "instruction-1": "1. Otevřete odkaz nebo naskenujte QR kód",
        "instruction-2":
          "2. Pošlete <code>/newbot</code> na adresu <code>@BotFather</code>",
        "instruction-3":
          "3. Vyberte jméno a uživatelské jméno pro svého robota.",
        "instruction-4": "4. Zkopírujte API token, který obdržíte.",
      },
      step2: {
        title: "Krok 2: Připojte svého robota",
        description:
          "Vložte API token, který jste obdrželi od účtu @BotFather, a vyberte výchozí pracovní prostor, se kterým bude váš bot komunikovat.",
        "bot-token": "Token Bot",
        connecting: "Připojování...",
        "connect-bot": "Bot pro připojení",
      },
      security: {
        title: "Doporučené bezpečnostní nastavení",
        description:
          "Pro zvýšení bezpečnosti, nakonfigurujte tyto nastavení v účtu @BotFather.",
        "disable-groups": "— Zabránit přidávání bot do skupin",
        "disable-inline":
          "— Zabraňte použití robota při vyhledávání v reálném čase.",
        "obscure-username":
          "Použijte neobvyklé uživatelské jméno pro robota, abyste snížili jeho snadnou identifikovatelnost.",
      },
      "toast-enter-token": "Prosím, zadejte token pro robota.",
      "toast-connect-failed": "Nedaří se připojit k botovi.",
    },
    connected: {
      status: "Spojené",
      "status-disconnected": "Neaktivní – token může být prošlý nebo neplatný",
      "placeholder-token": "Vložte nový token pro robota...",
      reconnect: "Znovu se spojit",
      workspace: "Pracovní prostor",
      "bot-link": "Odkaz na robota",
      "voice-response": "Reakce na hlasový vstup",
      disconnecting: "Odpojování...",
      disconnect: "Odpojit",
      "voice-text-only": "Pouze text",
      "voice-mirror":
        "Zrcadlo (odpovězte hlasem, když uživatel pošle hlasovou zprávu)",
      "voice-always":
        "Vždy uveďte zvukový záznam (odesílejte zvukový záznam ke každé odpovědi)",
      "toast-disconnect-failed": "Nepodařilo se odpojit automat.",
      "toast-reconnect-failed": "Nedaří se znovu navázat spojení s botem.",
      "toast-voice-failed": "Nepodařilo se aktualizovat hlasový režim.",
      "toast-approve-failed": "Neúspěšné schválení uživatele.",
      "toast-deny-failed": "Nezucceededo v odmítnutí uživatele.",
      "toast-revoke-failed": "Nezdařilo se zrušit uživatelskou účet.",
    },
    users: {
      "pending-description":
        "Uživatelé, kteří čekají na ověření. Porovnejte kód pro spárování, který je zde uveden, s tím, který je zobrazen v jejich chatu na Telegramu.",
      unknown: "Neznámé",
    },
  },
  scheduledJobs: {
    title: "Naplánované úkoly",
    enableNotifications:
      "Povolte oznámení v prohlížeči pro výsledky hledání práce",
    description:
      "Vytvořte opakující se úkoly s umělou inteligencí, které se spouští podle stanoveného harmonogramu. Každý úkol provede zadaný požadavek s volitelnými nástroji a uloží výsledek pro pozdější kontrolu.",
    newJob: "Nová pracovní pozice",
    loading: "Načítání...",
    emptyTitle: "V současné době nejsou naplánovány žádné úkoly.",
    emptySubtitle: "Vytvořte si jeden, abyste začali.",
    table: {
      name: "Jméno",
      schedule: "Harmonogram",
      status: "Stav",
      lastRun: "Poslední běh",
      nextRun: "Další běh",
      actions: "Akce",
    },
    confirmDelete: "Jste si jisti, že chcete tento naplánovaný úkol smazat?",
    toast: {
      deleted: "Práce smazána",
      triggered: "Úkol byl úspěšně spuštěn.",
      triggerFailed: "Nepodařilo se spustit danou úlohu.",
      triggerSkipped: "Práce na tomto projektu již probíhá.",
      killed: "Práce byla úspěšně ukončena",
      killFailed: "Nebylo možné zastavit pracovní činnost.",
    },
    row: {
      neverRun: "Nikdy nespěchejte",
      viewRuns: "Prohlídky",
      runNow: "Začněte hned",
      enable: "Povolit",
      disable: "Vypnout",
      edit: "Upravit",
      delete: "Smazat",
    },
    modal: {
      titleEdit: "Upravit naplánovanou úlohu",
      titleNew: "Nový naplánovaný úkol",
      nameLabel: "Jméno",
      namePlaceholder: "např. Denní přehled novinek",
      promptLabel: "Výzva",
      promptPlaceholder: "Instrukce k provedení při každém spuštění...",
      scheduleLabel: "Harmonogram",
      modeBuilder: "Stavební firma",
      modeCustom: "Na míru vyrobené",
      cronPlaceholder:
        "Výraz pro vyjadřování časového intervalu (např. 0 9 * * *)",
      currentSchedule: "Současný harmonogram:",
      toolsLabel: "Nářadí (volitelné)",
      toolsDescription:
        "Vyberte, které nástroje lze pro tuto úlohu použít. Pokud žádný není vybrán, úloha bude spuštěna bez použití jakýchkoli nástrojů.",
      toolsSearch: "Vyhledávání",
      toolsNoResults: "Žádný nástroj neodpovídá",
      required: "Nutné",
      requiredFieldsBanner:
        "Prosím, vyplňte všechny povinné pole, abyste mohli vytvořit inzerát.",
      cancel: "Zrušit",
      saving: "Úspora...",
      updateJob: "Aktualizovat pracovní pozici",
      createJob: "Vytvořte pracovní pozici",
      jobUpdated: "Pozice byla aktualizována",
      jobCreated: "Vytvořena pozice",
    },
    builder: {
      fallbackWarning:
        'Tento výraz nelze upravit vizuálně. Pokud jej chcete zachovat, přejděte do režimu "Custom". Jinak můžete změnit cokoliv níže, abyste jej nahradili.',
      run: "Běhat",
      frequency: {
        minute: "každou minutu",
        hour: "za hodinu",
        day: "denně",
        week: "každý týden",
        month: "měsíční",
      },
      every: "Každý",
      minuteOne: "1 minuta",
      minuteOther: "{{count}} minut",
      atMinute: "V minutě",
      pastEveryHour: "v každou hodinu",
      at: "V",
      on: "Na",
      onDay: "Jednoho dne",
      ofEveryMonth: "každého měsíce",
      weekdays: {
        sun: "Slunce",
        mon: "Pondělí",
        tue: "Úterý",
        wed: "Středa",
        thu: "Čtvrtek",
        fri: "Pátek",
        sat: "Sobota",
      },
    },
    runHistory: {
      back: "Zpět na nabídku práce",
      title: "Historie běhu: {{name}}",
      schedule: "Harmonogram:",
      emptyTitle: "Dosud nebyla žádná úspěšná realizace tohoto projektu.",
      emptySubtitle: "Spusťte úlohu nyní a zkontrolujte její výsledky.",
      runNow: "Začněte hned",
      table: {
        status: "Stav",
        started: "Začal",
        duration: "Délka",
        error: "Chyba",
      },
      stopJob: "Zastavit práci",
    },
    runDetail: {
      loading: "Načítám podrobnosti o běhu...",
      notFound: "Nemožná nalezení běhu.",
      back: "Zpět",
      unknownJob: "Neznámá pracovní pozice",
      runHeading: "{{name}} — Spustit #{{id}}",
      duration: "Doba trvání: {{value}}",
      creating: "Vytváření...",
      threadFailed: "Nedaří se vytvořit vlákno.",
      sections: {
        prompt: "Návod",
        error: "Chyba",
        thinking: "Myšlenky ({{count}})",
        toolCalls: "Volání nástrojů ({{count}})",
        files: "Soubory ({{count}})",
        response: "Reakce",
        metrics: "Metriky",
      },
      metrics: {
        promptTokens: "Klíčová slova:",
        completionTokens: "Tokeny pro dokončení:",
      },
      stopJob: "Zastavení práce",
      killing: "Zastavte...",
      continueInThread: "Pokračovat v chatu",
    },
    toolCall: {
      arguments: "Argumenty:",
      showResult: "Zobrazit výsledek",
      hideResult: "Skryt výsledek",
    },
    file: {
      unknown: "Neznámý soubor",
      download: "Stáhnout",
      downloadFailed: "Nepodařilo se stáhnout soubor",
      types: {
        powerpoint: "Prezentace v programu PowerPoint",
        pdf: "Dokument ve formátu PDF",
        word: "Dokument ve formátu Word",
        spreadsheet: "Tabulka (v programu)",
        generic: "Soubor",
      },
    },
    status: {
      completed: "Dokončeno",
      failed: "Neúspěšné",
      timed_out: "Časový limit dosáhl",
      running: "Běh",
      queued: "Na čekací listině",
    },
  },
  upload: {
    progress: {
      ocr: "Page {{current}}/{{total}} (text recognition)",
      page: "Page {{current}}/{{total}}",
      vlm: "Page {{current}}/{{total}} (reading pictures/figures {{vlmK}}/{{vlmN}})",
      vlmLoad: "Loading image understanding model... (first time is slower)",
      vlmUnload: "Finishing image understanding and freeing memory...",
      vlmFallback:
        "Image understanding unavailable; continuing with standard text recognition",
      parsing: "Parsing page {{current}} of {{total}}... (Tesseract OCR)",
      stage1: "Stage 1: PDF → Markdown OCR Conversion...",
      stage2: "Stage 2: Embedding Markdown into Workspace RAG...",
      complete: "✅ 100% Converted & Embedded!",
    },
  },
  workspace: {
    embedding: {
      progress:
        "Embedding chunk {{current}} of {{total}} into Workspace RAG...",
      complete: "✅ 100% Embedded into Workspace!",
    },
  },
  modelHub: {
    titleFull: "GeoRhizome Local Model Hub",
    title: "GeoRhizome Model Hub",
    hardwareAware: "HARDWARE-AWARE",
    subtitle: "Model serving, 1-click downloads, and RAM/VRAM resource manager",
    dragResize: "Drag / Resize",
    ram: "RAM:",
    vram: "VRAM:",
    backend: "BACKEND:",
    topSpeed: "TOP SPEED:",
    filter: "Filter models...",
    footer: "GeoRhizome AI Engine • Hardware-Aware",
    active: "Active",
    tabs: {
      current: "Current Models",
      downloaded: "Downloaded Models",
      chat: "Chat & Reasoning",
      embedder: "Embedder",
      reranker: "Reranker",
      hfSearch: "HuggingFace Search",
      sparse: "Sparse Search",
      vision: "Image Understanding",
    },
    quants: {
      all: "All Quants",
      optimal: "Q4_K_M (Optimal Fit)",
      high: "Q8_0 (High Quality)",
      light: "Q2_K (Ultra Light)",
    },
    actions: {
      offloadModel: "Offload Model",
      offloadEmbedder: "Offload Embedder",
      offloadReranker: "Offload Reranker",
      purge: "Purge All Caches",
      onboardServe: "Onboard & Serve",
      downloadOnboard: "Download & Onboard",
      delete: "Delete",
      offload: "Offload",
    },
    sparse: {
      title: "Sparse Search Encoder",
      description:
        "Keyword-aware sparse encoder that complements dense search.",
      statusRunning: "Running",
      statusStopped: "Stopped",
      serve: "Start",
      offload: "Stop and free memory",
      memoryNote: "Loads on demand; stopping it releases its memory.",
    },
    vision: {
      title: "Image understanding model",
      description:
        "Reads text in pictures and figures embedded in PDFs at upload time (scanned pages use standard text recognition). Loaded only while in use to save memory.",
      download: "Download",
      serve: "Start",
      offload: "Release",
      status: {
        unloaded: "Not loaded",
        loading: "Loading",
        idle: "Idle",
        busy: "Processing",
        missingBinary: "Runtime not installed",
        missingRuntime: "Visual C++ runtime missing",
      },
      hint: "Image understanding can slow uploads.",
      statusLabel: "Status",
      filesReady: "Model files ready",
      filesMissing: "Model files not downloaded",
      downloadStarted: "Download started. This may take a few minutes.",
    },
  },
  knowledgeSync: {
    title: "Knowledge Sync",
    description:
      "Configure access for publishing and syncing encrypted knowledge archives.",
    saving: "Saving…",
    saved: "Saved.",
    notConfigured: "Not configured",
    pat: {
      heading: "GitHub access token",
      hint: "Stored encrypted on this server. It is never shown again.",
      configured: "Configured (…{{last4}})",
      placeholder: "github_pat_…",
      save: "Save token",
      remove: "Remove token",
      removeTitle: "Remove GitHub access token?",
      removeBody:
        "Remove GitHub access token? Publishing will stop until a new token is saved.",
      keep: "Keep token",
    },
    passphrase: {
      heading: "Team passphrase",
      hint: "At least 12 characters. Share it with co-workers outside this app.",
      tooShort: "Passphrase must be at least 12 characters.",
      configured: "Configured",
      save: "Save passphrase",
      clear: "Clear passphrase",
      clearTitle: "Clear passphrase",
      clearBody:
        "Clear the team passphrase? You will be asked for it again on the next sync.",
      keep: "Keep passphrase",
      changeWarning:
        "Changing the passphrase does not re-encrypt existing releases. They stay readable only with the old passphrase until re-published.",
    },
    prompt: {
      title: "Enter team passphrase",
      body: "Ask your administrator for the team passphrase. It will be saved encrypted on this machine.",
      save: "Save and continue",
      dismiss: "Not now",
    },
    errors: {
      KS_E_PAT_INVALID:
        "GitHub access token is missing or invalid. Save one in Settings → Knowledge Sync.",
      KS_E_PASSPHRASE_TOO_SHORT: "Passphrase must be at least 12 characters.",
      forbidden: "Only administrators can change this setting.",
      KS_E_PASSPHRASE:
        "Wrong team passphrase. Check it with your administrator.",
      KS_E_AUTH_TAG: "Archive damaged or incomplete — re-download.",
      KS_E_TRUNCATED: "Archive damaged or incomplete — re-download.",
      KS_E_MISSING_FINAL: "Archive damaged or incomplete — re-download.",
      KS_E_PARAMS:
        "Archive uses unsupported encryption settings. Update GeoRhizome or ask the administrator to re-publish.",
      KS_E_UNSAFE_ENTRY:
        "Archive contains an unsafe file path and was rejected. Nothing was changed.",
      KS_E_MANIFEST:
        "Archive format is incompatible with this version. Update GeoRhizome or re-publish.",
      KS_E_SPARSE_INTEGRITY:
        "The sparse index data failed its integrity check, so this archive cannot be imported. Use an archive that the sender exported again.",
      KS_E_UNKNOWN: "Knowledge Sync failed. Try again.",
      KS_E_BUSY: "Another operation is already running on this workspace.",
      KS_E_SYNCING: "This workspace is being synced. Try again shortly.",
      KS_E_DISK_SPACE: "Not enough free disk space for this operation.",
      KS_E_EMBEDDER_MISMATCH:
        "Archive was built with a different embedding model.",
      KS_E_DIM_MISMATCH: "Archive vector dimension does not match this system.",
      KS_E_NO_BACKUP: "No backup is available to roll back to.",
      KS_E_VERSION_STALE:
        "Archive version is not newer than the synced version.",
      KS_E_DOCID_CONFLICT:
        "A document in the archive already belongs to another workspace.",
      KS_E_EXPORT_INCOMPLETE:
        "Export failed because a referenced document is missing.",
      KS_E_SIZE_LIMIT: "Archive exceeds the allowed size.",
      KS_E_NOT_FOUND: "The requested item was not found.",
      KS_E_PREVIEW_INVALID: "Import preview is missing or expired.",
      KS_E_FORBIDDEN: "You do not have permission for this action.",
      KS_E_TARGET_UNSYNCED:
        "A local workspace with this name was never synced; confirm overwrite.",
      KS_E_ARCHIVE_EXISTS:
        "An archive with this version already exists; it was not overwritten.",
      KS_E_GITHUB: "GitHub request failed. Try again.",
      KS_E_TAG_RESERVED:
        "GitHub has reserved this release tag; a new version number could not be allocated.",
      KS_E_PART_HASH:
        "A downloaded part failed its integrity check. Retry the sync.",
      KS_E_CANCELLED: "Cancelled.",
      KS_E_INTERRUPTED:
        "The server restarted before this job finished. Retry to start again.",
      KS_E_JOB_NOT_FOUND: "Job not found.",
      KS_E_NO_PAT:
        "No GitHub token is configured. Ask an administrator to save one in Settings → Knowledge Sync.",
      KS_E_CATALOG: "The catalog could not be read from GitHub.",
    },
    sync: {
      started: "Sync started. Please wait...",
      done: "Sync completed.",
      failed: "Sync error: {{message}}",
    },
    status: {
      upToDate: "Up to date",
      updateAvailable: "Update available",
      localOnly: "Local only",
      notOnMachine: "Not on this machine",
      notSynced: "Not synced — Sync to restore",
      interrupted: "Interrupted",
      couldNotCheck: "Could not check for updates",
      setPassphrase: "Set passphrase",
      configured: "Configured",
    },
    actions: {
      sync: "Sync version",
      syncVersion: "Sync version",
      confirmSync: "Confirm sync",
      rollback: "Rollback version {{version}}",
      wipe: "Wipe (this machine only)",
      wipeThisMachine: "Wipe this machine",
      publish: "Publish version {{version}}",
      delete: "Delete",
      deleteVersion: "Delete version",
      deleting: "Deleting...",
      wiping: "Wiping...",
      cancel: "Cancel",
      cancelDisabledImporting: "Cannot cancel while importing",
      retry: "Retry",
      retrySync: "Retry sync",
      retryPublish: "Retry publish",
      refresh: "Check for updates",
      checking: "Checking",
      setPassphrase: "Set passphrase",
      close: "Close",
      loadingPreview: "Loading preview...",
      openPage: "Open Knowledge Sync",
    },
    page: {
      title: "Knowledge Sync",
      description:
        "Sync published knowledge into this machine. Sync runs only when you start it.",
      lastChecked: "Last checked {{time}}",
      neverChecked: "Never checked",
      passphraseBannerTitle: "Set passphrase to check for updates",
      passphraseBannerBody:
        "Sync and update checks need the team passphrase from your administrator.",
      dangerZone: "Danger zone",
      dangerZoneBody:
        "Wipe removes local copies only. Published versions on GitHub are never changed here.",
      empty: "No published knowledge yet",
      emptyBody:
        "An admin can publish a workspace from its Knowledge Sync tab in workspace settings.",
      localVersion: "Local version",
      publishedVersion: "Published version",
      notAvailable: "None",
    },
    tab: {
      title: "Knowledge Sync",
      description:
        "Publish this workspace as an encrypted version on GitHub and manage published versions.",
      localVersion: "Local version",
      publishedVersion: "Published version",
      publishHelper:
        "Creates a new encrypted version on GitHub. The previous version stays until the new one is published.",
      noPassphrase: "Set the team passphrase before publishing.",
      readOnly: "Only administrators can publish or delete versions.",
      setupNeeded:
        "Add a GitHub token and team passphrase in Knowledge Sync settings to publish.",
      openSettings: "Open Knowledge Sync settings",
    },
    versions: {
      title: "Published versions",
      empty: "No published versions yet",
      emptyBody: "Publish this workspace to create the first version.",
      latest: "Latest",
      colVersion: "Version",
      colPublished: "Published",
      colSize: "Size",
      colParts: "Parts",
      colDocuments: "Documents",
      colActions: "Actions",
    },
    localArchive: {
      title: "Local archive",
      description:
        "Export this workspace to an encrypted archive on this machine, or import an archive from the exports folder.",
      exportButton: "Export archive",
      exporting: "Exporting...",
      exportDone: "Exported {{name}} (v{{version}}, {{size}})",
      archiveNameLabel: "Archive file name",
      archiveNamePlaceholder: "e.g. workspace-v3.ksarchive",
      previewButton: "Preview import",
      previewing: "Reading archive...",
      previewTitle: "Import preview",
      previewVersion: "Version",
      previewDocs: "Documents",
      previewSize: "Size",
      previewCompatible: "Compatible",
      previewIncompatible: "Incompatible",
      previewLocalOnly: "Local-only documents to be removed: {{count}}",
      previewBlocking: "Import is blocked",
      confirmButton: "Confirm import",
      confirming: "Importing...",
      discardButton: "Discard",
      importDone: "Import completed.",
      adminOnlyExport: "Only administrators can export.",
      invalidName: "Enter the archive file name only (no folders).",
      passphraseLabel: "Team passphrase",
      passphrasePlaceholder: "Passphrase from your admin",
      passphraseHintSaved:
        "The saved passphrase will be used. Enter one only to import with a different passphrase.",
      passphraseHintNone: "Enter the team passphrase from your admin.",
      passphraseNote:
        "The passphrase is not saved and is cleared when you leave this screen.",
      unsyncedLabel:
        "I confirm this replaces the unsynced local data with the same name",
      unsyncedWarning:
        "This workspace name has not been synced. Importing replaces its local documents. Review the details before checking this box.",
    },
    sparse: {
      title: "Sparse index rebuild needed",
      readyLine: "Sparse index: included ({{rowCount}} chunks)",
      reason: {
        v1_archive:
          "This is a v1 archive with no sparse index, so search uses dense vectors only after import.",
        build_mismatch:
          "The sparse index in this archive was built with a different model than this machine uses, so search uses dense vectors only after import.",
        mixed:
          "The sparse index in this archive was built with more than one model build, so search uses dense vectors only after import.",
        unknown:
          "The model that built this archive's sparse index is not recorded, so search uses dense vectors only after import.",
        partial:
          "The sparse index covers only some chunks ({{rowsWithSparse}} / {{rowCount}}), so search uses dense vectors only after import.",
      },
      nonAdminHint: "Ask an admin to rebuild the sparse index.",
      exportIncluded: "Exported with the sparse index ({{rowCount}} chunks).",
      exportNeedsRebuild:
        "Exported, but the sparse index will need a rebuild when imported.",
    },
    syncDialog: {
      title: "Sync {{name}}",
      version: "Version",
      size: "Size",
      documents: "Documents",
      compatibility: "Compatibility",
      compatible: "Compatible",
      incompatible: "Incompatible",
      localOnlyDocs: "Local-only documents to be removed: {{count}}",
      chatSettingsNote: "Your chat settings stay the same.",
      wipeLink: "Wipe this machine's copy",
    },
    deleteVersion: {
      title: "Delete version {{version}}?",
      bodyPlain:
        "The GitHub release and its tag for version {{version}} are deleted. This cannot be undone.",
      bodyLatest: "The workspace will fall back to version {{fallback}}.",
      bodyLast: "This workspace will be removed from the catalog.",
    },
    wipe: {
      title: "Wipe this machine's copy?",
      body: "This deletes the local vectors, documents, synced version marker and rollback backup for this workspace. Your workspace and chat settings are kept. Published versions on GitHub are not affected.",
    },
    rollbackModal: {
      title: "Rollback version {{version}}?",
      body: "Local documents and vectors are replaced with version {{version}}. Your chat settings stay the same.",
      confirm: "Rollback version {{version}}",
    },
    sidebar: {
      updateAvailable: "Update available",
      syncVersion: "Sync",
      wipeThisMachine: "Wipe (this machine only)",
      link: "Knowledge Sync",
      toSettings:
        "Passphrase or GitHub token needed? Open Knowledge Sync settings.",
      toSync:
        "Looking to sync workspaces on this machine? Open Knowledge Sync.",
    },
    phases: {
      preview: "Preview",
      pack: "Pack",
      encrypt: "Encrypt",
      upload: "Upload",
      download: "Download",
      verify: "Verify",
      import: "Import",
    },
    job: {
      cancelled: "Cancelled",
      interrupted:
        "The server restarted before this job finished. Retry to start again.",
      awaitingConfirm: "Waiting for confirmation",
      percent: "{{percent}}%",
    },
    toast: {
      syncDone: "Sync complete",
      publishDone: "Publish complete",
      rollbackDone: "Rollback complete",
      wipeDone: "Wiped this machine's copy",
      deleteDone: "Version deleted",
      failed: "{{action}} failed: {{message}}",
      cancelled: "Cancelled",
      interrupted: "The server restarted before this job finished.",
    },
    jobKind: {
      sync: "Sync",
      publish: "Publish",
      rollback: "Rollback",
    },
  },
};

export default TRANSLATIONS;
