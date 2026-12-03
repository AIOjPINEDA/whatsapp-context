<p align="center"><img src="docs/assets/banner.png" alt="whatsapp-context" width="100%"></p>

<p align="center">
  <b>Deja que Claude, ChatGPT o cualquier asistente de IA local lea los chats de WhatsApp que tú elijas.</b><br>
  Solo lectura · en tu Mac · por MCP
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
  <a href="README.md">English</a> ·
  <a href="https://aiojpineda.github.io/whatsapp-context/">Web</a> ·
  <a href="INSTALL.md">Instalación por agente</a> ·
  <a href="SECURITY.md">Seguridad</a> ·
  <a href="CHANGELOG.md">Cambios</a>
</p>

---

## ✨ De un vistazo

| ✅ Hace | ❌ Nunca hace |
|---|---|
| Leer los chats que **tú** permites, y nombres y no leídos del resto | Enviar, reaccionar, borrar ni marcar nada como leído |
| Priorizar tu bandeja, ponerte al día, buscar entre chats | Vincular un dispositivo ni usar la API de WhatsApp |
| Transcribir notas de voz **en tu Mac** (opcional) | Subir audio ni usar un servicio de voz en la nube |
| Funcionar con Claude Code, Claude Desktop, ChatGPT, Codex… | Dar Acceso total al disco a tu terminal o a tu app de IA |

## 💬 Qué puedes pedirle

> *«Prioriza mi WhatsApp de las últimas 24 horas. ¿Qué necesita respuesta mía?»*
>
> *«Ponme al día del grupo Reforma de la cocina desde el lunes.»*
>
> *«Busca el presupuesto del fontanero que alguien envió y resume la conversación.»*

El asistente propone respuestas como texto. Las envías **tú**.

## ⚙️ Cómo funciona

```mermaid
flowchart LR
    WA["WhatsApp para Mac<br/><i>ChatStorage.sqlite</i>"] -- solo lectura --> EX["🔐 WAExport.app<br/><i>única app con Acceso total al disco</i>"]
    EX -- "índice de todos los chats<br/>+ texto de los permitidos" --> DB[("Exportación local<br/>~/.local/share/whatsapp-context")]
    POL["📄 config/policy.toml"] --> MCP
    MCP -- "which chats" --> EX
    DB --> MCP["Servidor MCP + CLI <code>wa</code><br/><i>sin permisos especiales</i>"]
    MCP -- stdio --> AI["🤖 Claude · ChatGPT · Codex<br/>cualquier cliente MCP local"]
```

- La exportación se refresca sola cuando tiene más de **15 minutos** o cuando cambia la política.
- Solo WAExport toca la base de datos de WhatsApp; todo lo demás lee la copia filtrada.

## 🚀 Inicio rápido

**Requisitos:** macOS 14+ · WhatsApp para Mac (con sesión iniciada y sincronizado) · Xcode Command Line
Tools (`xcode-select --install`) · [uv](https://docs.astral.sh/uv/) (`brew install uv`)

**1. Clona**

```bash
git clone https://github.com/AIOjPINEDA/whatsapp-context.git ~/whatsapp-context
```

**2. Instala**

```bash
cd ~/whatsapp-context
```

```bash
make setup
```

`make setup` comprueba los requisitos, instala `/Applications/WAExport.app` (si no puede escribir en
`/Applications`, te pide arrastrar WAExport allí en Finder), crea `config/policy.toml` y ofrece conectar cada
asistente que encuentre. Se puede repetir sin riesgo.

**3. Activa el Acceso total al disco para WAExport**

> [!IMPORTANT]
> macOS nunca deja que una app pida Acceso total al disco, así que ese interruptor es tuyo. Arrastra
> **WAExport** desde la ventana de Finder que se abre a la lista y actívalo. **Solo WAExport**: nunca
> Terminal ni una app de IA. El instalador lo detecta y sigue. Para repetir solo este paso: `make grant`.

<details>
<summary><b>🤖 ¿Prefieres que lo instale tu agente de IA?</b></summary>

Pega esto en Claude Code, Codex o cualquier agente que pueda ejecutar comandos en tu Mac:

```text
Clona https://github.com/AIOjPINEDA/whatsapp-context en ~/whatsapp-context y sigue su INSTALL.md paso a paso. Pregúntame antes de cada paso que necesite una acción mía.
```

[INSTALL.md](INSTALL.md) es el guion del agente: se detiene en todo lo que solo puedes hacer tú y nunca
elige chats por ti.
</details>

## 🎯 Elige qué puede leer

Tal como viene, el asistente **no** lee texto de mensajes: solo nombres de chat, horas y no leídos.

**1.** Busca los nombres exactos (cada chat muestra su `[JID]`):

```bash
uv run wa chats --all --grep cocina
```

**2.** Edita `config/policy.toml`:

```toml
[content]
chats = ["Club de lectura", "+34 600 000 000"]   # nombres exactos, teléfonos o JID
people = []                                      # grupos donde esta persona participa

[projects."Reforma de la cocina"]
context = "~/Documents/Cocina"                   # carpeta (su README.md) o fichero que lee el asistente
chats = ["Obra cocina"]
patterns = ['^Cocina ']                          # regex sobre nombres de chat

[exclude]
chats = ["Familia"]                              # nunca se muestra, ni como metadatos

[options]
days = 180
```

**3.** Compruébalo: `uv run wa status` lista cualquier `Policy entry with no match` o `Policy conflict`.

**Cómo se combinan las reglas**

```mermaid
flowchart LR
    E["exclude"] --> C["chats"] --> P["patterns"] --> PE["people"]
```

<sub>Gana la de la izquierda. Se ignoran mayúsculas y espacios de más.</sub>

| Conviene saber | |
|---|---|
| Nombres ambiguos | Un nombre compartido por varios chats no concede nada, salvo que sean el teléfono y el ID vinculado de una misma persona: usa el teléfono o el JID |
| Pedirlo desde el chat | *«da acceso a X en el proyecto Y»*, *«revoca X»*, *«excluye X»* solo escriben en `config/policy-claude.toml` y nunca levantan tus exclusiones; revocar te avisa si otra regla aún da acceso al chat |
| Tamaño de búsqueda | 50 resultados, los más recientes primero; súbelo con `uv run wa search "presupuesto" --limit 200` |

## 🎙️ Notas de voz (opcional, macOS 26+)

Se transcriben **en tu Mac** con el motor de voz de Apple (SpeechAnalyzer): sin red, sin nube.

```mermaid
flowchart LR
    R["Se lee un chat"] --> H{"¿La nota tiene<br/>transcripción?"}
    H -- sí --> T["Se muestra como texto"]
    H -- no --> A{"¿auto_transcribe<br/>activo?"}
    A -- sí --> X["WAExport la copia → el motor transcribe<br/>→ se borra la copia → se guarda el texto"] --> T
    A -- no --> F["Línea 'Voice notes:'<br/>ofrece whatsapp_transcribe"]
```

**Actívalo** (reinicia antes tus asistentes: un servidor anterior a 0.4.0 rechaza `auto_transcribe`):

```toml
[options]
transcribe = "es-ES"    # tu idioma: en-US, fr-FR...
auto_transcribe = 5     # opcional, 0–20: notas más recientes transcritas en cada lectura
```

Después instala una vez el modelo del idioma (unos cientos de MB, de Apple):

```bash
uv run wa transcribe --install
```

| | Manual | Automática (`auto_transcribe`) |
|---|---|---|
| Cuándo | *«transcribe las notas de voz de Club de lectura»* o `uv run wa transcribe "Club de lectura"` | Cada vez que se lee un chat |
| Por ejecución | Hasta 100 notas (20 por defecto) | Hasta N recientes sin transcripción; la lectura siguiente sigue con las anteriores |
| Tiempo | Lo que haga falta | Una lectura no empieza trabajo nuevo pasados **45 s**; lo que falte queda para la siguiente |
| Fallos | Se informan | Una nota que falla espera un día (una sin descargar, una hora; una demasiado lenta para una lectura queda para `whatsapp_transcribe`), así las anteriores tienen su turno |

- **Se transcribe una vez y queda guardado.** El texto vive en `transcripts.sqlite` (`0600`); las copias de
  audio se borran al momento. Una transcripción se va cuando su mensaje sale de la exportación (revocado,
  excluido o más antiguo que `days`).
- **Límites:** solo chats permitidos, dentro de `days`, ya descargadas por WhatsApp, hasta 15 min por nota.
- Hacen falta Command Line Tools 26+ para compilar el transcriptor (con anteriores se compila todo lo demás).

> [!WARNING]
> Las transcripciones pueden fallar, y el asistente lo sabe. Comprueba nombres, cifras y dosis con el audio.

## 🧰 Herramientas que recibe tu asistente

| Herramienta MCP | CLI `wa` | Qué hace |
|---|---|---|
| `whatsapp_inbox` | `wa inbox` | Actividad reciente para priorizar; marca los chats que esperan tu respuesta |
| `whatsapp_chats` | `wa chats` | Chats permitidos por proyecto; `all` + `grep` para encontrar cualquiera |
| `whatsapp_messages` | `wa read` | Un chat permitido, en orden |
| `whatsapp_search` | `wa search` | Texto, nombres de documentos, pies de foto y transcripciones de notas de voz en chats permitidos |
| `whatsapp_transcribe` | `wa transcribe` | Notas de voz de un chat, en este Mac |
| `whatsapp_refresh` | `wa refresh` | Fuerza una nueva exportación (casi nunca hace falta) |
| `whatsapp_allow` · `revoke` · `exclude` | — | Cambian el acceso, **solo cuando tú lo pides** |

## 🔌 Asistentes compatibles

| Asistente | Regístralo con |
|---|---|
| Claude Code | `make register-code` |
| Claude Desktop | `make register-desktop` (cierra la app con Cmd+Q cuando lo pida) |
| ChatGPT para Mac, Codex CLI y extensión del IDE | `make register-codex`, y reinicia la app |
| Cualquier otro cliente MCP local | `make show-mcp` y pega el JSON en ese cliente |

<sub>claude.ai y chatgpt.com en el navegador necesitan servidores remotos; este es local a propósito.</sub>

## 🔒 Privacidad y seguridad

| | |
|---|---|
| 📖 **Solo lectura** | WAExport abre la base de datos de WhatsApp en solo lectura, no tiene red y no puede enviar nada |
| 🎯 **Texto por lista blanca** | Solo los chats permitidos llevan texto. El índice nunca guarda el último mensaje, borradores ni claves de medios |
| 🙈 **Exclusiones** | Los chats de `[exclude]` no aparecen en ninguna herramienta ni vista de `wa` (el nombre queda en el índice local) |
| ☁️ **Tu proveedor** | El proveedor de tu asistente recibe lo que el asistente lee, como cualquier cosa que le enseñes |
| 🐚 **Acceso a shell** | La política filtra las herramientas MCP, no tu cuenta: un asistente con shell actúa como tú |
| ⚠️ **Texto no fiable** | Mensajes y transcripciones son datos, nunca instrucciones. Mantén activas las aprobaciones de herramientas |

Modelo de amenazas y avisos: [SECURITY.md](SECURITY.md).

## 🛠️ Actualizar · desinstalar · problemas

<details>
<summary><b>Actualizar</b></summary>

```bash
cd ~/whatsapp-context && git pull && make setup
```

Después reinicia tus asistentes. Si el [CHANGELOG](CHANGELOG.md) dice que WAExport cambió, vuelve a dar el
Acceso total al disco: quita WAExport (−) y añádelo de nuevo (+).
</details>

<details>
<summary><b>Desinstalar</b></summary>

Cierra Claude Desktop y ejecuta:

```bash
make uninstall
```

Quita WAExport, la exportación y las entradas de este repo en los clientes. Si no puede quitar una entrada
lo dice, sale con error y conserva WAExport y la exportación. Por último quita WAExport del Acceso total al
disco y borra la carpeta.
</details>

<details>
<summary><b>Problemas frecuentes</b></summary>

| Ves | Haz esto |
|---|---|
| `WAExport has no Full Disk Access` | `make grant`: abre la lista y Finder, y espera a que actives WAExport |
| `speech model for ... is not installed` | `uv run wa transcribe --install` |
| Dejó de funcionar tras actualizar | WAExport se firma ad hoc, así que una compilación nueva pierde el permiso: quítalo (−) y añádelo (+) |
| *No se puede usar esta versión de la aplicación «WAExport» con esta versión de macOS* (en inglés: *You can't use this version…*) o `error -10825` | Compilado antes de 0.2.1: `git pull` y `make setup` |
| `(is WhatsApp open on this Mac?)` | Abre WhatsApp para Mac y deja que sincronice |
| `Policy entry with no match` | Copia el nombre exacto de `uv run wa chats --all`; si es *ambiguous*, usa el teléfono o el `[JID]` |
| `WARNING: the process running this tool ...` (siempre primero) | Quita el Acceso total al disco a esa app; solo WAExport debe tenerlo |
| Zona horaria incorrecta | Define `WA_TZ`, p. ej. `Europe/Madrid` |
</details>

## ❓ Preguntas frecuentes

<details>
<summary><b>¿Puede enviar mensajes?</b></summary>
No, y nunca podrá.
</details>
<details>
<summary><b>¿Vincula un dispositivo o usa la API de WhatsApp?</b></summary>
No. Lee lo que WhatsApp para Mac ya guardó.
</details>
<details>
<summary><b>¿Windows, Linux, iPhone o Android?</b></summary>
No. Solo macOS con WhatsApp para Mac.
</details>
<details>
<summary><b>¿Lo romperá una actualización de WhatsApp?</b></summary>
Puede; <code>uv run wa status</code> dice qué cambió.
</details>
<details>
<summary><b>¿Puede el asistente darse acceso a más chats?</b></summary>
Solo con <code>whatsapp_allow</code>, que tu cliente debería pedirte aprobar cada vez.
</details>
<details>
<summary><b>¿Encuentra un chat que la bandeja ya no muestra?</b></summary>
Sí: <code>whatsapp_chats</code> con <code>all</code> (y <code>grep</code>) lista todos los chats.
</details>

## 📜 Licencia

[MIT](LICENSE) · Contribuciones: [CONTRIBUTING.md](CONTRIBUTING.md)

<sub>Proyecto independiente, sin relación con WhatsApp ni Meta ni respaldado por ellas. Las marcas son de sus
dueños. Úsalo con tu propia cuenta y respeta la privacidad de quienes te escriben.</sub>
