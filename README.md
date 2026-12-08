# Taylor Transcript Automation

Download Panopto captions for a Taylor's myTIMeS module you can access. The tool saves lecture and tutorial transcripts in separate folders for each module. On subsequent runs, it skips recordings whose transcripts were already saved successfully.

## Setup

Clone this repository or download and extract its ZIP, then open a terminal in the project folder.

### Windows

Install Python 3.10 or later and run these commands in PowerShell.

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\python.exe extract.py
```

### macOS

Use macOS 14 Sonoma or later on an Apple silicon or Intel Mac. If you need Python, install [Python 3.13 for macOS](https://www.python.org/downloads/macos/). In Terminal, create a fresh environment on your Mac and install Playwright's Chromium.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m playwright install chromium
.venv/bin/python extract.py
```

When moving from Windows, create a new `.venv` on the Mac and sign in again in Chromium on your first run.

## Use the extractor

1. Paste the myTIMeS course URL when prompted.
2. Complete Taylor's sign-in in the Chromium window. Wait for the course and its Panopto sidebar to appear, then press Enter in the terminal.
3. If the Panopto viewer asks you to sign in, complete that step too. Press Enter once the recording player is visible.
4. Paste another course URL or type `exit` to close the program.

Transcripts are written under `transcripts/`, with `Lectures`, `Tutorials`, and `Unclassified` subfolders and a combined `All_Transcripts.txt` for each module. The script keeps your browser session in `browser_profile/`. Keep these folders and recording metadata private.

If you used the earlier single-module extractor, put that course URL on one line in a local `legacy_course_url.txt` beside `extract.py`. You can then press Enter at the URL prompt to use that course, and the script can reuse the earlier recording list and successful transcript downloads. Git ignores this file.
