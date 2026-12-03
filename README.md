<p align="center"><img src="docs/assets/banner.png" alt="whatsapp-context" width="100%"></p>

<p align="center">
  <b>Let Claude, ChatGPT or any local AI assistant read the WhatsApp chats you choose.</b><br>
  Read-only · on your Mac · over MCP
</p>

<p align="center">
  <a href="https://github.com/AIOjPINEDA/whatsapp-context/releases"><img src="https://img.shields.io/github/v/release/AIOjPINEDA/whatsapp-context?color=25D366" alt="Release"></a>
  <a href="https://github.com/AIOjPINEDA/whatsapp-context/actions/workflows/test.yml"><img src="https://github.com/AIOjPINEDA/whatsapp-context/actions/workflows/test.yml/badge.svg" alt="Tests"></a>
  <img src="https://img.shields.io/badge/macOS-14%2B-555555" alt="macOS 14+">
  <img src="https://img.shields.io/badge/python-3.12%2B-3776AB" alt="Python 3.12+">
  <img src="https://img.shields.io/badge/MCP-stdio-6366f1" alt="MCP stdio">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="MIT"></a>
</p>

<p align="center">
  <a href="README.es.md">Español</a> ·
  <a href="https://aiojpineda.github.io/whatsapp-context/">Website</a> ·
  <a href="INSTALL.md">Agent install</a> ·
  <a href="SECURITY.md">Security</a> ·
  <a href="CHANGELOG.md">Changelog</a>
</p>

---

## ✨ At a glance

| ✅ It does | ❌ It never does |
|---|---|
| Read the chats **you** allow, plus names and unread counts of the rest | Send, react, delete or mark anything as read |
| Prioritise your inbox, catch you up, search across chats | Link a device or use the WhatsApp API |
| Transcribe voice notes **on your Mac** (optional) | Upload audio or use a cloud speech service |
| Work with Claude Code, Claude Desktop, ChatGPT, Codex… | Give Full Disk Access to your terminal or AI app |

## 💬 What you can ask

> *"Prioritise my WhatsApp from the last 24 hours. What needs a reply from me?"*
>
> *"Catch me up on the Kitchen renovation group since Monday."*
>
> *"Find the plumber's quote someone sent and summarise the thread around it."*

The assistant suggests replies as text. **You** send them.

## ⚙️ How it works

```mermaid
flowchart LR
    WA["WhatsApp for Mac<br/><i>ChatStorage.sqlite</i>"] -- read-only --> EX["🔐 WAExport.app<br/><i>only app with Full Disk Access</i>"]
    EX -- "index of every chat<br/>+ text of allowed chats" --> DB[("Local export<br/>~/.local/share/whatsapp-context")]
    POL["📄 config/policy.toml"] --> MCP
    MCP -- "which chats" --> EX
    DB --> MCP["MCP server + <code>wa</code> CLI<br/><i>no special permissions</i>"]
    MCP -- stdio --> AI["🤖 Claude · ChatGPT · Codex<br/>any local MCP client"]
```

- The export refreshes itself when it is over **15 minutes** old or the policy changes.
- Only WAExport touches WhatsApp's database; everything else reads the filtered copy.

## 🚀 Quick start

**Requirements:** macOS 14+ · WhatsApp for Mac (signed in, synced) · Xcode Command Line Tools
(`xcode-select --install`) · [uv](https://docs.astral.sh/uv/) (`brew install uv`)

**1. Clone**

```bash
git clone https://github.com/AIOjPINEDA/whatsapp-context.git ~/whatsapp-context
```

**2. Set up**

```bash
cd ~/whatsapp-context
```

```bash
make setup
```

`make setup` checks requirements, installs `/Applications/WAExport.app` (if `/Applications` isn't writable,
it asks you to drag WAExport there in Finder), creates `config/policy.toml` and offers to connect every
assistant it finds. Safe to run again.

**3. Switch on Full Disk Access for WAExport**

> [!IMPORTANT]
> macOS never lets an app ask for Full Disk Access, so this switch is yours. Drag **WAExport** from the
> Finder window that opens into the list and turn it on. **Only WAExport**: never Terminal or an AI app.
> The installer notices and carries on. To repeat just this step later: `make grant`.

<details>
<summary><b>🤖 Prefer to let your AI agent install it?</b></summary>

Paste this into Claude Code, Codex or any agent that can run commands on your Mac:

```text
Clone https://github.com/AIOjPINEDA/whatsapp-context into ~/whatsapp-context and follow its INSTALL.md step by step. Ask me before every step that needs my action.
```

[INSTALL.md](INSTALL.md) is the agent's runbook: it stops for anything only you can do and never picks
chats for you.
</details>

## 🎯 Choose what it can read

Out of the box the assistant reads **no** message text: only chat names, times and unread counts.

**1.** Find exact names (each chat shows its `[JID]`):

```bash
uv run wa chats --all --grep kitchen
```

**2.** Edit `config/policy.toml`:

```toml
[content]
chats = ["Book club", "+34 600 000 000"]   # exact names, phone numbers or JIDs
people = []                                # groups where this person is active

[projects."Kitchen renovation"]
context = "~/Documents/Kitchen"            # folder (its README.md) or file the assistant reads
chats = ["Kitchen renovation crew"]
patterns = ['^Kitchen ']                   # regex on chat names

[exclude]
chats = ["Family"]                         # never shown, not even as metadata

[options]
days = 180
```

**3.** Check it: `uv run wa status` lists any `Policy entry with no match` or `Policy conflict`.

**How rules combine**

```mermaid
flowchart LR
    E["exclude"] --> C["chats"] --> P["patterns"] --> PE["people"]
```

<sub>Left wins. Case and extra spaces are ignored.</sub>

| Good to know | |
|---|---|
| Ambiguous names | A name shared by several chats grants nothing, unless they are one person's phone and linked ID: use the phone number or the JID |
| Asking from the chat | *"give access to X in project Y"*, *"revoke X"*, *"exclude X"* write only to `config/policy-claude.toml` and can never lift your exclusions; revoke tells you if another rule still grants the chat |
| Search size | 50 results, newest first; raise with `uv run wa search "quote" --limit 200` |

## 🎙️ Voice notes (optional, macOS 26+)

Transcribed **on your Mac** with Apple's speech engine (SpeechAnalyzer): no network, no cloud.

```mermaid
flowchart LR
    R["Chat is read"] --> H{"Voice note<br/>has a transcript?"}
    H -- yes --> T["Shown as text"]
    H -- no --> A{"auto_transcribe<br/>on?"}
    A -- yes --> X["WAExport copies it → engine transcribes<br/>→ copy deleted → text cached"] --> T
    A -- no --> F["'Voice notes:' line<br/>offers whatsapp_transcribe"]
```

**Turn it on** (restart your assistants first: a server older than 0.4.0 rejects `auto_transcribe`):

```toml
[options]
transcribe = "es-ES"    # your language: en-US, fr-FR...
auto_transcribe = 5     # optional, 0–20: newest notes transcribed on every read
```

Then install the language model once (a few hundred MB, from Apple):

```bash
uv run wa transcribe --install
```

| | Manual | Automatic (`auto_transcribe`) |
|---|---|---|
| Trigger | *"transcribe the voice notes in Book club"* or `uv run wa transcribe "Book club"` | Every time a chat is read |
| Per run | Up to 100 notes (default 20) | Up to N newest without a transcript; the next read moves on to older ones |
| Time | As long as needed | A read starts no new work after **45 s**; what is left goes to the next read |
| Failures | Reported | A note that fails waits a day (an undownloaded one, an hour; one too slow for a read is left to `whatsapp_transcribe`), so older notes get their turn |

- **Transcribed once, kept as text.** Text lives in `transcripts.sqlite` (`0600`); audio copies are
  deleted at once. A transcript goes when its message leaves the export (revoked, excluded, older than `days`).
- **Limits:** allowed chats only, inside `days`, already downloaded by WhatsApp, up to 15 min per note.
- Needs Command Line Tools 26+ to build the transcriber (older ones build everything else).

> [!WARNING]
> Transcripts can be wrong, and the assistant is told so. Check names, numbers and doses against the audio.

## 🧰 Tools your assistant gets

| MCP tool | `wa` CLI | What it does |
|---|---|---|
| `whatsapp_inbox` | `wa inbox` | Recent activity to prioritise; flags chats awaiting your reply |
| `whatsapp_chats` | `wa chats` | Allowed chats by project; `all` + `grep` to find any chat |
| `whatsapp_messages` | `wa read` | One allowed chat, in order |
| `whatsapp_search` | `wa search` | Text, document names, captions and voice-note transcripts in allowed chats |
| `whatsapp_transcribe` | `wa transcribe` | Voice notes of one chat, on this Mac |
| `whatsapp_refresh` | `wa refresh` | Force a new export (rarely needed) |
| `whatsapp_allow` · `revoke` · `exclude` | — | Change access, **only when you ask** |

## 🔌 Supported assistants

| Assistant | Register with |
|---|---|
| Claude Code | `make register-code` |
| Claude Desktop | `make register-desktop` (quit the app with Cmd+Q when asked) |
| ChatGPT for Mac, Codex CLI and IDE extension | `make register-codex`, then restart the app |
| Any other local MCP client | `make show-mcp` and paste the JSON into that client |

<sub>claude.ai and chatgpt.com in the browser need remote servers; this one is local on purpose.</sub>

## 🔒 Privacy & security

| | |
|---|---|
| 📖 **Read-only** | WAExport opens WhatsApp's database read-only, has no network and cannot send anything |
| 🎯 **Allowlisted text** | Only allowed chats carry text. The index never holds last-message text, drafts or media keys |
| 🙈 **Exclusions** | `[exclude]` chats are hidden from every tool and `wa` view (the name stays in the local index) |
| ☁️ **Your provider** | Your assistant's provider receives whatever the assistant reads, like anything you show it |
| 🐚 **Shell access** | The policy filters the MCP tools, not your account: an assistant with a shell runs as you |
| ⚠️ **Untrusted text** | Messages and transcripts are data, never instructions. Keep tool approvals on |

Threat model and reporting: [SECURITY.md](SECURITY.md).

## 🛠️ Update · uninstall · troubleshooting

<details>
<summary><b>Update</b></summary>

```bash
cd ~/whatsapp-context && git pull && make setup
```

Then restart your assistants. If the [CHANGELOG](CHANGELOG.md) says WAExport changed, re-grant Full Disk
Access: remove WAExport (−) and add it again (+).
</details>

<details>
<summary><b>Uninstall</b></summary>

Quit Claude Desktop, then:

```bash
make uninstall
```

It removes WAExport, the export and this repo's client entries. If an entry cannot be removed it says so,
exits with an error and keeps WAExport and the export. Finally remove WAExport from Full Disk Access and
delete the folder.
</details>

<details>
<summary><b>Troubleshooting</b></summary>

| You see | Do this |
|---|---|
| `WAExport has no Full Disk Access` | `make grant`: it opens the list and Finder, and waits until you switch WAExport on |
| `speech model for ... is not installed` | `uv run wa transcribe --install` |
| It stopped working after an update | WAExport is signed ad hoc, so a new build loses the grant: remove it (−) and add it again (+) |
| *You can't use this version of the application "WAExport"* or `error -10825` | Built before 0.2.1: `git pull`, then `make setup` |
| `(is WhatsApp open on this Mac?)` | Open WhatsApp for Mac and let it sync |
| `Policy entry with no match` | Copy the exact name from `uv run wa chats --all`; if *ambiguous*, use the phone number or `[JID]` |
| `WARNING: the process running this tool ...` (always first) | Remove Full Disk Access from that app; only WAExport should have it |
| Wrong time zone | Set `WA_TZ`, e.g. `Europe/Madrid` |
</details>

## ❓ FAQ

<details>
<summary><b>Can it send messages?</b></summary>
No, and it never will.
</details>
<details>
<summary><b>Does it link a device or use the WhatsApp API?</b></summary>
No. It reads what WhatsApp for Mac already stored.
</details>
<details>
<summary><b>Windows, Linux, iPhone or Android?</b></summary>
No. macOS with WhatsApp for Mac only.
</details>
<details>
<summary><b>Will a WhatsApp update break it?</b></summary>
Possibly; <code>uv run wa status</code> names what changed.
</details>
<details>
<summary><b>Can the assistant grant itself more chats?</b></summary>
Only with <code>whatsapp_allow</code>, which your client should ask you to approve each time.
</details>
<details>
<summary><b>Can it find a chat the inbox no longer shows?</b></summary>
Yes: <code>whatsapp_chats</code> with <code>all</code> (and <code>grep</code>) lists every chat.
</details>

## 📜 License

[MIT](LICENSE) · Contributions: [CONTRIBUTING.md](CONTRIBUTING.md)

<sub>Independent project, not affiliated with or endorsed by WhatsApp or Meta. Trademarks belong to their
owners. Use it with your own account and respect the privacy of the people who write to you.</sub>
