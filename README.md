<div align="center">
  <h1>dockflow</h1>
  <p>Native macOS utility that turns the free space beside your Dock into a shelf for files, recent screenshots, downloads, and notes.</p>

  <p>
    <a href="https://github.com/gui23x/dockflow/releases/latest">
      <img src="https://img.shields.io/github/v/release/gui23x/dockflow?style=flat-square" alt="Release">
    </a>
    <img src="https://img.shields.io/badge/macOS-12%2B-black?style=flat-square&logo=apple" alt="macOS 12+">
    <img src="https://img.shields.io/badge/Python-3.10%2B-blue?style=flat-square&logo=python&logoColor=white" alt="Python 3.10+">
    <img src="https://img.shields.io/github/license/gui23x/dockflow?style=flat-square" alt="License">
  </p>

  <p>
    <a href="https://github.com/gui23x/dockflow/releases/latest"><strong>Download Latest Release (.dmg)</strong></a>
  </p>
</div>

---

https://github.com/user-attachments/assets/a7265f42-be8f-4fa2-a6fb-693e1529d3eb

> Built with Python and native PyObjC bindings (AppKit, Quartz, and QuickLook).

## Features

- **Shelf:** Temporary drag-and-drop area for files and folders. Dragging an item into a Finder folder moves it and removes it from the shelf (hold `Option` to copy). Includes a freeze mode to pin items and individual remove buttons.
- **Recent:** Displays only screenshots and screen recordings, with pagination to browse older captures.
- **Downloads:** Lists recent files from `~/Downloads` with single-click opening.
- **Notes:** Optional quick-notes scratchpad with automatic local saving.
- **Hover Preview:** Preview images, videos, and PDFs simply by hovering over any item using `QLPreviewView`.
- **Context Menu:** Right-click to copy an image directly to the clipboard, copy the file, open, or reveal in Finder.
- **Kanban Layout:** Customization window to move modules between Left Side, Right Side, and Hidden, reorder items, and switch panel sizes (Small, Medium, Large).
- **Responsive Positioning:** Tracks Dock dimensions and position in real time, automatically shifting panels upward when the Dock spans the full screen width.
- **Launch at Login:** Option to register or remove a user `LaunchAgent`.

## Installation

1. Download `dockflow.dmg` from the [Latest Release](https://github.com/gui23x/dockflow/releases/latest).
2. Open the `.dmg` and drag `dockflow` to your **Applications** folder.
3. Since this build is not notarized, right-click the app and choose **Open** on first launch, or run:
   ```bash
   xattr -cr /Applications/dockflow.app
