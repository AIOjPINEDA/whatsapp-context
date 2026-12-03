APP := build/WAExport.app
INSTALLED ?= /Applications/WAExport.app
REGISTER := uv run --locked --quiet python -I scripts/register.py
# Build for the oldest macOS the app declares and for this Mac's own CPU (native even from a Rosetta
# shell). Without -target, swiftc picks its own default minimum: the Command Line Tools (Swift 6.2) on
# macOS 27 pick 28.0, newer than the running system, and macOS refuses to open the app (-10825).
MACOS_MIN := $(shell /usr/libexec/PlistBuddy -c "Print :LSMinimumSystemVersion" helper/Info.plist 2>/dev/null)
ARCH := $(shell [ "$$(/usr/sbin/sysctl -n hw.optional.arm64 2>/dev/null)" = 1 ] && echo arm64 || echo x86_64)
# rm -rf only ever touches a path that ends in /WAExport.app.
CHECK_INSTALLED := case "$(INSTALLED)" in */WAExport.app) ;; *) echo "INSTALLED must end in /WAExport.app" >&2; exit 1 ;; esac

# A recipe that fails leaves no half-written target behind (e.g. an unsigned WAExport).
.DELETE_ON_ERROR:

.PHONY: help setup grant build install lint test uninstall register-code register-desktop register-codex show-mcp

help:
	@echo "whatsapp-context: read-only, policy-filtered WhatsApp for local AI assistants (macOS)"
	@echo ""
	@echo "  make setup             interactive install: checks, build, Full Disk Access, policy, clients"
	@echo "  make grant             open Full Disk Access with WAExport ready to add, and wait until it works"
	@echo "  make test              build the helper, lint and run the tests (synthetic data only)"
	@echo "  make lint              run ruff on the Python code"
	@echo "  make build             compile and ad hoc sign build/WAExport.app"
	@echo "  make install           copy WAExport.app to $(INSTALLED) (re-grant Full Disk Access after)"
	@echo "  make register-code     register the MCP server in Claude Code"
	@echo "  make register-desktop  register in Claude Desktop (asks you to quit it with Cmd+Q)"
	@echo "  make register-codex    register in ChatGPT for Mac / Codex (~/.codex/config.toml)"
	@echo "  make show-mcp          print the server command for any other MCP client"
	@echo "  make uninstall         remove WAExport, the export and this repo's client entries"

setup:
	@INSTALLED="$(INSTALLED)" scripts/setup.sh

grant:
	@INSTALLED="$(INSTALLED)" scripts/grant.sh

# The transcriber needs the macOS 26 SDK (Command Line Tools 26+); older toolchains build WAExport only.
SDK_MAJOR := $(shell xcrun --show-sdk-version 2>/dev/null | cut -d. -f1)
TRANSCRIBER := $(shell [ "$(SDK_MAJOR)" -ge 26 ] 2>/dev/null && echo build/wa-transcribe)

build: $(APP)/Contents/MacOS/WAExport $(TRANSCRIBER)
	@[ -n "$(TRANSCRIBER)" ] || echo "Skipped build/wa-transcribe (voice notes): it needs Command Line Tools 26 or later."

# Voice-note transcriber: no Full Disk Access, no bundle; needs macOS 26 at run time (it says so before).
build/wa-transcribe: transcriber/main.swift Makefile
	mkdir -p build
	swiftc -O -target $(ARCH)-apple-macos$(MACOS_MIN) -o $@ transcriber/main.swift

$(APP)/Contents/MacOS/WAExport: helper/main.swift helper/Info.plist Makefile
	@[ -n "$(MACOS_MIN)" ] || { echo "helper/Info.plist has no LSMinimumSystemVersion" >&2; exit 1; }
	mkdir -p $(APP)/Contents/MacOS
	cp helper/Info.plist $(APP)/Contents/Info.plist
	swiftc -O -target $(ARCH)-apple-macos$(MACOS_MIN) -o $@ helper/main.swift
	codesign --force --sign - --options runtime --identifier local.whatsapp-context.waexport $(APP)

# Ad hoc signature: Full Disk Access is tied to this exact build. After every install
# the old grant stops working silently: remove WAExport (-) and add it again (+).
install: build
	@$(CHECK_INSTALLED)
	rm -rf "$(INSTALLED)"
	ditto "$(APP)" "$(INSTALLED)"
	@echo "Installed $(INSTALLED). In System Settings > Privacy & Security > Full Disk Access: remove WAExport (-) if it was listed, then add it again (+)."

lint:
	uv run --locked ruff check .

test: build lint
	uv run --locked pytest -q

uninstall:
	@$(CHECK_INSTALLED)
	@$(REGISTER) remove
	rm -rf "$(INSTALLED)" "$(HOME)/.local/share/whatsapp-context"
	@echo "Now remove WAExport from System Settings > Privacy & Security > Full Disk Access."

register-code:
	@$(REGISTER) claude-code

register-desktop:
	@$(REGISTER) claude-desktop

# ChatGPT desktop app, Codex CLI and IDE extension share ~/.codex/config.toml.
register-codex:
	@$(REGISTER) codex

show-mcp:
	@$(REGISTER) show
