# Using Ollama with ELI — a start-to-finish guide (no tech knowledge needed)

This guide is for anyone who wants ELI to use an **Ollama** model. You don't need
to understand any of the words below — just follow the steps for your computer.

**The short version:** install Ollama once, choose it in ELI, pick a model. ELI has a
window for the rest: it starts and stops Ollama, downloads models and says what is
running.

---

## What is Ollama (in one sentence)?

Ollama is a free program that runs AI "brains" (models) on your own computer. ELI
can borrow those brains instead of using its own. Everything stays on your machine,
except with Ollama's *cloud* models, which run on Ollama's servers. ELI lists
and uses those only while its Net toggle is on.

**You do NOT need Ollama to use ELI** — ELI comes with its own brain. Ollama is
only if you *want* to use models you've set up in Ollama.

---

## Step 1 — Install Ollama (once)

Pick your computer:

### Windows
1. Go to **https://ollama.com/download** in your web browser.
2. Click **Download for Windows**, then run the file you downloaded.
3. Click through the installer (Next → Next → Finish). That's it — Ollama now
   starts automatically every time your computer turns on. You'll see a small
   llama icon near your clock.

### macOS (Apple computers)
1. Go to **https://ollama.com/download**.
2. Click **Download for macOS**, open the downloaded file, and drag **Ollama**
   into your Applications folder.
3. Open **Ollama** once from Applications. It runs quietly in the menu bar (top of
   your screen) from now on.

### Linux
1. Open a **Terminal**.
2. Copy-paste this one line and press Enter:
   ```
   curl -fsSL https://ollama.com/install.sh | sh
   ```
3. That installs Ollama and sets it to run in the background.

---

## Step 2 — Get a model (once)

A model is the actual "brain". The easy way is inside ELI (Step 3): type its name and
press **Get a model**. You can also do it with a command. Open a **Terminal**
(macOS/Linux) or **Command Prompt / PowerShell** (Windows) and type:

```
ollama pull llama3.2
```

Wait for it to finish (it downloads a few gigabytes the first time). You can pull
others later — `ollama pull qwen2.5`, `ollama pull mistral`, and so on. Browse them
at **https://ollama.com/library**.

> Tip: a smaller model like `llama3.2` or `qwen2.5:3b` is a good first choice — it
> loads faster and runs on modest computers.

---

## Step 3 — Tell ELI to use Ollama

1. Start ELI. On the **first screen** find **Provider** near the top and choose **Ollama**.
   Later, the same window opens from **⚙** in the toolbar or **Set up Ollama…** on the Models page.
2. If it says Ollama is not running, press **Start**.
3. Pick a model from the list, or type a name from Ollama's library (for example
   `llama3.2`) and press **Get a model**.
4. Press **Use this model**.

That's it. ELI now thinks with that model, and everything else in the window works as before.

---

## Step 4 — Change it whenever you like

- **Another Ollama model:** pick it from the **Ollama** list in the toolbar.
- **Back to ELI's own brain:** pick one of ELI's own models (GGUF) in the model list.
- **Stopping Ollama:** press **Stop** in the ⚙ window. When you close ELI, it stops Ollama
  itself if it was ELI that started it. If Ollama was already running, ELI leaves it alone.

---

## If something doesn't work

Look at the small light beside **Ollama** in the toolbar: green means it is running. If it is
not, open **⚙** and press **Start**. If that does not help:

**1. Is Ollama installed?**
Open a Terminal / Command Prompt and type `ollama list`. If it says *command not
found*, go back to **Step 1**.

**2. Is a model downloaded?**
If `ollama list` is empty, do **Step 2** (`ollama pull llama3.2`).

**3. Start it by hand (rarely needed):**
- **Windows / macOS:** just open the **Ollama** app (Start menu / Applications).
- **Linux:** type `systemctl --user start ollama` — or `ollama serve` and leave
  that window open.

**4. Ollama on a *different* computer (advanced):**
In the ⚙ window, type that machine's address (e.g. `192.168.1.20` — you don't need
`http://` or a port, ELI fills those in). On that other machine, start Ollama with
`OLLAMA_HOST=0.0.0.0:11434 ollama serve` and allow port `11434` through its
firewall. ELI's Net toggle can stay **off** for a machine on your own network; an
address on the internet needs it **on**.

---

## The one-minute version

1. Install Ollama from **https://ollama.com/download** (once).
2. In ELI's first screen: **Provider → Ollama → Start**.
3. Type a model's name, **Get a model**, then **Use this model**. Done.
