# CodyNick_Gadgets_Updater — v4.7 complete

Windows technician GUI for updating compatible CodyNick STM32 gadgets through
an Arduino Uno CJP. Includes COM-port selection, a local firmware list, BIN
browsing, live operation logs, progress, automatic backup and recovery.

## Start

1. Keep this project in a writable folder.
2. Double-click **Start_Updater.bat**.
3. Choose the CJP port (COM6 on the tested machine).
4. Choose **Seven-segment — original firmware** from **Local firmware**, or
   browse an application BIN.
5. Click **Upgrade gadget** and follow the connection prompts. The app handles
   CJP preparation, backup, programming and verification.

Python, tkinter and pyserial are required. The tested computer already has them.
For another computer, install Python and run `py -m pip install -r requirements.txt`.
AVRDUDE is discovered in Arduino15's Arduino/MiniCore packages, or can be browsed
manually together with its matching `../etc/avrdude.conf`.

## Files

| Path | Purpose |
| --- | --- |
| `app/` | GUI, programming engine, CJP v6 gateway, bootloader profiles and tests |
| `firmware/` | Application BIN collection and per-file metadata |
| `Start_Updater.bat` | Launch the GUI |
| `Build_Windows_EXE.bat` | Optional local Windows EXE build |
| `docs/GITHUB_SETUP.md` | Repository creation, publishing and daily use |
| `docs/OPERATING_GUIDE.md` | Firmware import, update and recovery instructions |

## Add firmware

Tick **Add browsed BIN to local firmware folder**, then browse a BIN. It is
copied into `firmware/`, appears in the list, and gets checksum metadata. No
network connection is needed. Exact duplicates are reused; existing versions
are never replaced. Untick the checkbox to use an external BIN without adding it.

**GitHub push commands…** displays Command Prompt commands for reviewing,
committing and pushing firmware from a local Git clone. No GitHub Desktop is
required and no upload occurs automatically. See the setup guide for first use.

## Programming behavior

Supported devices report PID `0444`, 16 or 32 KB flash, and either the original
verified bootloader profile or the supplied STM32F030K6 bootloader profile.
All 1312 bytes defined by the supplied K6 HEX must match. Backup only is also
available for unknown bootloaders; Upgrade/Restore continue to reject them.
The supplied bootloader HEX is a reference and is never flashed onto the gadget. Binaries must be application
images intended for `0x08000800`. The tool checks size, initial stack and reset
vector; those checks cannot prove correct linking, interrupt remapping, gadget
type or runtime behavior. Selecting the correct gadget firmware remains essential.

The complete BIN is written at `0x08000800`. No first-2-KB skipping occurs inside
the BIN. Device flash pages 0 and 1 are excluded by host and gateway firmware.
Before writing, each flash block is read twice and a verified main-flash backup
is saved. Changed application pages are erased and written page by page, preserving all
bytes after the BIN from the current backup. Each page and then the entire
flash are verified. Preserved trailing data must suit the new application.

Backups and logs stay in `%LOCALAPPDATA%\CJP Upgrader`, outside this project.
**Restore backup…** accepts the original GUI v1 backups as well as new ones.
Keep each backup's `original.bin` and `backup.json` together. Main-flash backups
do not include option bytes. Recovery relies on the preserved bootloader and
working power/communication. Full details are in the operating guide.

## Build and verification

`Run_Tests.bat` runs the simulated flash, workflow and firmware catalog tests.
All 37 automated tests passed during preparation, including duplicate imports,
version preservation, checksum tampering, backup-before-write and recovery.
The original CJP v5 programming workflow was successfully tested on the
seven-segment gadget. This complete version includes the catalog, command-line Git guidance,
blue-to-green status LED and K6 bootloader recognition. Physical K6 recognition
and LED behavior still need testing on the user's hardware.

`Build_Windows_EXE.bat` builds the executable in the project root, beside
`firmware/`. Python is not needed on a computer running that EXE; AVRDUDE and
its matching configuration remain required. The compiled EXE is ignored by Git.
Its Windows build has not been executed in this development environment.

No open-source license is selected in this starter; choose the project's
licensing policy before publishing it publicly.

## Connection LED

The first CJP pixel is blue while waiting and green after handshake and device
identification succeed. A failed serial operation returns it to blue. It does
not continuously detect unplugging. Green does not establish upgrade completion.

## First test

Run **Backup only** with the K6 gadget and inspect the `BOOTLOADER_PROFILE` line.
This does not erase/write the gadget. Use Start_Updater.bat rather than any
previously built EXE. See docs/K6_PROFILE.md for the profile checks.

## Remembered AVRDUDE location

Select AVRDUDE once with Browse. A valid executable/configuration pair is
saved immediately to `%LOCALAPPDATA%\CJP Upgrader\settings.json`. The saved
location is reused on restart, including from other copies of this updater.
Manually typed paths are saved when starting an operation. If the saved files
are moved or missing, automatic Arduino-package detection is tried again.
The preference is local to this PC/user and is not committed to GitHub.

## Device detection and named readback

**Detect device…** prepares the Uno CJP and reads the gadget flash capacity and
reserved bootloader area without gadget erase/write. The information text box
shows PID, capacity, bootloader recognition and a capacity-based MCU suggestion.
This cannot establish the exact chip package or gadget function.

**Read back…** asks for a BIN filename and location before connecting. By default it reads
the entire main flash once (enable the double-read checkbox for comparison), keeps the standard verified recovery backup, and
exports a verified full-flash BIN to the selected location. Restore still uses
the automatic backup's `backup.json`; the exported BIN includes the bootloader
and must not be selected as an application firmware BIN.

## v4.3 readback speed

PC–CJP communication now uses 115200 baud with gateway v7. The gadget stays
at 9600 baud, 8E1. Readback defaults to one device read with transport CRC and
saved-file verification. Enable the double-read checkbox for independent reads
and comparison. Upgrade and restore always retain double-read backups.
The gateway is still uploaded before every operation. Physical throughput and
115200-baud reliability require testing on the connected CJP hardware.

## v4.4 upgrade speed

Upgrade and restore skip unchanged application pages by default. Enable
**Force rewrite all application pages** to rewrite even identical pages.
Gateway v8 acknowledges each write without an additional block read; the host
still verifies blank pages after erase, completed pages after writing, and the
entire flash at the end (including skipped pages and the bootloader).
Double-read recovery backups remain mandatory before upgrade and restore.
An identical image reports Already up to date after final flash verification.

## v4.5 Advanced readback options

**Advanced…** controls the backup comparison read, erased-page blank check,
written-page readback, final full-flash check, readback-only comparison and
detection comparison. Force rewrite is also in this window. Apply commits
changes; Cancel discards them; Restore defaults resets the draft controls.
Settings are saved for the next run. Default programming checks are unchanged.
A first flash read and verified saved recovery backup remain mandatory. Disabling
checks reduces error detection; logs and completion text report the active checks.
No per-block write readback is performed by gateway v8.

## v4.6 timing and saved settings

Readback, upgrade and restore completion/error dialogs report total elapsed time
from operation start, including gateway preparation and connection prompts.
Advanced Apply saves all options, including force rewrite, in the shared per-PC
settings.json beside the remembered AVRDUDE path. Cancel leaves saved settings
unchanged. Restore defaults followed by Apply saves the default values.

## v4.7 progress and results

Progress updates after each page read/write block and throughout final flash
verification. Readback uses most of the bar for reading, then reaches 100%
after files are saved. Success draws 100% before showing the result dialog.
Completion dialogs show a short result and elapsed time; backup paths and
verification details remain in the live log.
