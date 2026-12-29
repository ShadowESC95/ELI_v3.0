# Using Ollama with ELI — a start-to-finish guide (no tech knowledge needed)

This guide is for anyone who wants ELI to use an **Ollama** model. You don't need
to understand any of the words below — just follow the steps for your computer.

**The short version:** install Ollama once, switch it on in ELI's toolbar, pick a model.

**You decide when it runs.** ELI starts Ollama only when you press its switch (or say yes when
ELI asks), and stops it when you switch it off or close ELI.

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
3. Click through the installer (Next → Next → Finish). Ollama then starts by itself every
   time your computer turns on (a small llama icon near your clock). To have it run only
   when you switch it on in ELI, turn it off in Task Manager → **Startup apps**.

### macOS (Apple computers)
1. Go to **https://ollama.com/download**.
2. Click **Download for macOS**, open the downloaded file, and drag **Ollama**
   into your Applications folder.
3. Open **Ollama** once from Applications. It sits in the menu bar (top of your screen). To
   have it run only when you switch it on in ELI, quit it there and take it out of System
   Settings → General → **Login Items**.

### Linux
1. Open a **Terminal**.
2. Copy-paste this one line and press Enter:
   ```
   curl -fsSL https://ollama.com/install.sh | sh
   ```
3. That installs Ollama and sets it to run in the background from every start of the
   computer. To have it run only when you switch it on in ELI:
   ```
   sudo systemctl disable --now ollama
   ```
   ELI finds the models that service kept.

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

1. In ELI's toolbar press **Ollama: OFF**. It turns to **Ollama: ON** once Ollama is ready.
2. Pick a model from the list beside it. No models yet? Press **⚙**, type a name from
   Ollama's library (for example `llama3.2`), press **Download**, then **Use this model**.

You can also choose it as ELI opens: on the **first screen** set **Provider** to **Ollama**
and pick a model. If Ollama is off, ELI asks whether to start it.

That's it. ELI now thinks with that model, and everything else in the window works as before.

---

## Step 4 — Change it whenever you like

- **Another Ollama model:** pick it from the **Ollama** list in the toolbar.
- **Stopping Ollama:** press **Ollama: ON** and it goes off. ELI answers with its own model
  (GGUF) again.
- **Closing ELI** stops the Ollama that ELI started, even if ELI is ended by force. One that
  was running before ELI (your system starts it, or you opened its app) stays on; hold the
  mouse over the switch and it says which it is.

---

## If something doesn't work

Look at the switch in the toolbar: **Ollama: ON** means it is running. If pressing it does not
turn it on, ELI says why. If that does not help:

**1. Is Ollama installed?**
Open a Terminal / Command Prompt and type `ollama list`. If it says *command not
found*, go back to **Step 1**.

**2. Is a model downloaded?**
If `ollama list` is empty, do **Step 2** (`ollama pull llama3.2`).

**3. Start it by hand (rarely needed):**
- **Windows / macOS:** just open the **Ollama** app (Start menu / Applications).
- **Linux:** type `sudo systemctl start ollama`, or `ollama serve` and leave that window
  open.

**4. Ollama on a *different* computer (advanced):**
In the ⚙ window, type that machine's address (e.g. `192.168.1.20` — you don't need
`http://` or a port, ELI fills those in). On that other machine, start Ollama with
`OLLAMA_HOST=0.0.0.0:11434 ollama serve` and allow port `11434` through its
firewall. ELI's Net toggle can stay **off** for a machine on your own network; an
address on the internet needs it **on**. ELI cannot start or stop Ollama there.

**5. Ollama and the internet:**
By itself, Ollama asks ollama.com which models to recommend each time it starts. While the
Net toggle is **off**, ELI starts it with that and its cloud models turned off, so it makes no
connection. An Ollama you or your system started is a separate program: ELI cannot change
what it does.

---

## The one-minute version

1. Install Ollama from **https://ollama.com/download** (once).
2. In ELI's toolbar: **Ollama: OFF** → it turns **ON**.
3. Pick a model beside it (**⚙** downloads one). Done. Press the switch again to stop it.
