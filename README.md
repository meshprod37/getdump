# GetDump

[![CI](https://github.com/markpekun/getdump/actions/workflows/ci.yml/badge.svg)](https://github.com/markpekun/getdump/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/markpekun/getdump)](https://github.com/markpekun/getdump/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)

[**Читать на русском языке (README.ru.md)**](README.ru.md)

Desktop application and headless CLI utility for saving educational course materials from the GetCourse platform for personal offline backup. Preserves the exact section and lesson structure, saving texts and interactive blocks as Markdown files, along with multimedia and file attachments.

<!-- TODO(screenshot): Add application screenshot -->
![GetDump Interface](docs/screenshot.png)

---

## Features

- **Intuitive GUI**: Modern interface built with CustomTkinter following a 3-step workflow.
- **Headless CLI**: Full-featured command-line interface for scripts and automated runs.
- **Preserves Course Hierarchy**: Ordered naming (`01_Section/01_Lesson/...`) matching the curriculum.
- **Markdown Text**: Converts lesson HTML content into clean GitHub Flavored Markdown.
- **Polls & Quizzes Extraction**: Extracts surveys (`опросы.md`) and quizzes (`тесты.md`) into structured documents.
- **Attachments Download**: Downloads PDFs, documents, spreadsheets, archives, and images into `files/`.
- **Audio & Video via yt-dlp**: Downloads media streams into `media/` with automatic format merging and skip of already downloaded files.
- **Course Manifest**: Generates a summary `структура.md` in the course root with comprehensive statistics and file catalog.
- **Cross-platform**: Runs on Windows, macOS, and Linux.

---

## Installation

### Method 1: Prebuilt Executable (Windows)

Download the standalone `getdump-win-x64.exe` from [**Releases**](https://github.com/markpekun/getdump/releases). No Python installation required.

### Method 2: From Source (Windows, macOS, Linux)

Requires **Python 3.11+**:

```bash
git clone https://github.com/markpekun/getdump.git
cd getdump
python -m venv .venv

# On Linux / macOS:
source .venv/bin/activate

# On Windows:
.venv\Scripts\activate

pip install -e .
```

---

## Getting `cookies.txt`

GetDump uses your existing authenticated browser session:

1. Install the browser extension **"Get cookies.txt LOCALLY"** ([Chrome Web Store](https://chromewebstore.google.com/detail/get-cookiestxt-locally/cclelndahbckbenkjhflpdbgdldlbecc) or [Firefox Add-ons](https://addons.mozilla.org/firefox/addon/get-cookies-txt-locally/)).
2. Log in to your school account on GetCourse in your browser.
3. Open the extension while on the school domain and click **Export**.
4. Save the exported `cookies.txt` file (default location: `~/.getdump/cookies.txt`).

---

## Usage

### GUI Mode

Launch GetDump without arguments:

```bash
python -m getdump
```

1. **Step 1: Login & Scan (`1. Войти и просканировать`)**:
   Paste the course or lesson URL, check the `cookies.txt` path, and click the button. GetDump authenticates your session and loads the lesson tree with checkboxes.
2. **Step 2: Download Text & Attachments (`2. Скачать текст и вложения`)**:
   Select desired lessons and click the button to save text, polls, quizzes, and file attachments.
3. **Step 3: Download Media (`3. Скачать медиа`)**:
   Downloads audio and video files. Re-running skips already completed downloads.

### CLI Mode

GetDump provides a headless command-line interface:

```bash
# Download complete course (text, attachments, media)
python -m getdump --url "https://school.getcourse.ru/teach/control/training/view/id/12345" --cookies cookies.txt --out ./MyCourse

# Download only text, quizzes, and attachments (skip audio/video)
python -m getdump --url "https://school.getcourse.ru/teach/control/training/view/id/12345" --no-media

# Download only audio and video (skip text)
python -m getdump --url "https://school.getcourse.ru/teach/control/training/view/id/12345" --no-text

# Download specific lesson IDs only
python -m getdump --url "https://school.getcourse.ru/teach/control/training/view/id/12345" --only 101,102,103

# Show version
python -m getdump --version
```

#### Exit Codes
- `0`: Completed successfully.
- `1`: Completed with partial lesson errors (details in stderr).
- `2`: Critical error (authentication failed, invalid arguments, network failure).

---

## Result Structure

Saved course directory structure:

```
Course_Title/
├── структура.md               # Summary manifest with statistics and file catalog
├── 01_Introduction/
│   ├── 01_First_Lesson/
│   │   ├── урок.md            # Lesson theory in Markdown
│   │   ├── опросы.md          # Extracted polls (if present)
│   │   ├── тесты.md           # Extracted tests/quizzes (if present)
│   │   ├── files/             # Document attachments (PDF, DOCX, ZIP, etc.)
│   │   │   └── presentation.pdf
│   │   └── media/             # Video and audio streams
│   │       └── video.mp4
│   └── 02_Second_Lesson/
│       └── ...
└── 02_Deep_Dive/
    └── ...
```

---

## Troubleshooting

- **"Не авторизован — проверьте cookies.txt"**:
  Your session has expired. Re-export `cookies.txt` from an active browser session while logged into the school website.
- **Media download errors**:
  Ensure cookies are up to date and that `yt-dlp` is on the latest version (`pip install -U yt-dlp`).
- **Rate limiting / Connection errors**:
  Adjust `REQUEST_DELAY_SEC` in `getdump/config.py` (default: 1.0s) to reduce request frequency.

---

## Disclaimer & Terms of Use

Please read [**DISCLAIMER.md**](DISCLAIMER.md) before use.

GetDump is intended solely for personal offline backup of course materials to which you have legitimate, paid access. Redistribution, public hosting, or commercial exploitation of downloaded materials is strictly prohibited and violates copyright and platform terms.
