<div align="center">

<img width="100%" src="https://capsule-render.vercel.app/api?type=waving&color=0:020617,50:075985,100:06B6D4&height=240&section=header&text=MoodleSync&fontSize=76&fontColor=FFFFFF&animation=fadeIn&fontAlignY=40&desc=YOUR%20ACADEMIC%20WORKFLOW.%20AUTOMATED.&descAlignY=64&descSize=16" alt="MoodleSync" />

<img src="https://readme-typing-svg.demolab.com?font=JetBrains+Mono&weight=600&size=20&duration=3000&pause=900&color=22D3EE&center=true&vCenter=true&width=700&lines=Synchronize.+Organize.+Stay+Ahead.;Your+Courses.+One+Workspace.;Built+for+Windows.+Powered+by+Python." alt="MoodleSync animated tagline" />

<br>

![Windows](https://img.shields.io/badge/Platform-Windows-0078D4?style=for-the-badge&logo=windows&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white)
![PyQt6](https://img.shields.io/badge/GUI-PyQt6-41CD52?style=for-the-badge&logo=qt&logoColor=white)
![Version](https://img.shields.io/badge/Version-2.5-06B6D4?style=for-the-badge)

[![Download](https://img.shields.io/badge/DOWNLOAD-WINDOWS_INSTALLER-0891B2?style=for-the-badge&logo=github&logoColor=white)](../../releases/latest)

**One workspace. Less manual work. More time to learn.**

[Overview](#-overview) · [Features](#-features) · [Architecture](#-architecture) · [Installation](#-installation) · [Build](#-build-from-source) · [Security](#-security--privacy)

</div>

---

## ⚡ Overview

**MoodleSync** is a Windows desktop application designed to streamline the academic workflow by synchronizing Moodle course materials, organizing local downloads, tracking deadlines, and monitoring course updates.

It combines a PyQt6 desktop interface with a Python synchronization engine and Windows scheduling capabilities, bringing routine academic tasks into a single workspace.

> Spend less time searching for course files and more time working with them.

## 🚀 Features

| Module | Capability |
| :--- | :--- |
| **Course Sync** | Discover courses and download available course materials. |
| **Smart Downloads** | Check for updates, filter file extensions, and configure download limits. |
| **Deadline Tracking** | View academic deadlines and export calendar data in ICS format. |
| **Background Monitoring** | Monitor updates using configurable watch intervals. |
| **Windows Scheduling** | Configure scheduled synchronization through Windows Task Scheduler. |
| **File Explorer** | Browse downloaded files, open their locations, and manage local content. |
| **Browser Authentication** | Support browser-based Moodle login with Chrome, Edge, or Firefox. |
| **Notifications** | Receive supported update and deadline notifications. |
| **Native Installer** | Install for the current user or all users, with optional desktop shortcuts. |

## 🧬 Architecture

```mermaid
flowchart TD
    U[User] --> GUI[PyQt6 Desktop Interface]
    GUI --> E[Python Synchronization Engine]
    T[Windows Task Scheduler] --> E
    E --> A[Browser Authentication]
    A --> M[Moodle Platform]
    E <--> M
    E --> F[Local Course Files]
    E --> D[Local State and Deadlines]
    E --> N[Notifications]
    D --> GUI
    F --> GUI
    classDef core fill:#083344,stroke:#22d3ee,color:#ffffff
    classDef node fill:#0f172a,stroke:#64748b,color:#ffffff
    class E,GUI core
    class U,T,A,M,F,D,N node
```

## 🛠 Technology Stack

<div align="center">

![Python](https://img.shields.io/badge/Python-3776AB?style=flat-square&logo=python&logoColor=white)
![Qt](https://img.shields.io/badge/PyQt6-41CD52?style=flat-square&logo=qt&logoColor=white)
![Selenium](https://img.shields.io/badge/Selenium-43B02A?style=flat-square&logo=selenium&logoColor=white)
![Requests](https://img.shields.io/badge/Requests-334155?style=flat-square)
![BeautifulSoup](https://img.shields.io/badge/BeautifulSoup4-334155?style=flat-square)
![Cryptography](https://img.shields.io/badge/Cryptography-334155?style=flat-square)
![PyInstaller](https://img.shields.io/badge/PyInstaller-0891B2?style=flat-square)
![Inno Setup](https://img.shields.io/badge/Inno_Setup-0891B2?style=flat-square)
![PowerShell](https://img.shields.io/badge/PowerShell-5391FE?style=flat-square&logo=powershell&logoColor=white)

</div>

## 📦 Installation

Once a Windows installer has been published, visit the [latest release](../../releases/latest) and download `MoodleSync_Setup.exe`.

1. Run the installer.
2. Choose installation for your account or all Windows users.
3. Select the installation directory.
4. Optionally create a desktop shortcut.
5. Launch MoodleSync and configure your Moodle session and download preferences.

The packaged application is designed to run without a separate Python installation. Browser authentication may require a supported browser and internet access.

## 💻 Build from Source

Open PowerShell in the repository root on Windows. The build script uses Python, PyInstaller, and Inno Setup, and can install missing build tools through `winget`.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\Build-Setup.ps1"
```

After a successful build:

```powershell
explorer.exe ".\release"
```

Expected distribution artifact:

```text
release/MoodleSync_Setup.exe
```

To run the source directly instead:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe moodle_gui.pyw
```

## 📂 Repository Structure

```text
MoodleSync/
├── moodle_gui.pyw          # Desktop interface
├── moodle_downloader.py    # Synchronization engine
├── requirements.txt       # Python dependencies
├── MoodleSync.spec        # PyInstaller configuration
├── MoodleSync.iss         # Inno Setup configuration
├── Build-Setup.ps1        # Automated Windows build
├── app.ico                # Application icon
└── README.md              # Project documentation
```

## 🔐 Security & Privacy

- Use only Moodle accounts and course resources you are authorized to access.
- Never commit session cookies, credentials, private configuration, or downloaded course materials to GitHub.
- Application data and scheduled tasks are designed to be scoped to individual Windows users.
- Review institutional policies before enabling automated synchronization.
- MoodleSync is an independent project, not an official Moodle product.

## 🛰 Roadmap

Potential future improvements (not yet claimed as implemented):

- [ ] Automated Windows build and release workflow
- [ ] Expanded compatibility testing across Moodle deployments
- [ ] Automated regression tests
- [ ] Installer signing and release checksums

## 🤝 Feedback

Found a bug or have an improvement in mind? Open an [issue](../../issues) with reproduction steps and relevant details. Remove private account information before sharing logs.

<div align="center">

---

**MOODLESYNC // ENGINEERED FOR A SMARTER WORKFLOW**

`SYNC` ━━━ `ORGANIZE` ━━━ `FOCUS`

<img width="100%" src="https://capsule-render.vercel.app/api?type=waving&color=0:020617,50:075985,100:06B6D4&height=120&section=footer" alt="Decorative footer" />

</div>
