<div align="center">
  <img src="logo.png" alt="CU Clipping Logo" width="120" />
  <h1>CU Clipping · AI Video Clip Studio</h1>
  <p><b>Turn long YouTube, Twitch, Kick, and local videos into viral 9:16 vertical shorts — 100% local, free, and private.</b></p>

  [![GitHub Repo](https://img.shields.io/badge/GitHub-CU--Clipping-5B46F6?style=for-the-badge&logo=github)](https://github.com/Rajshekharyadav/CU-Clipping)
  [![Instagram @iamrajyadav10](https://img.shields.io/badge/Instagram-%40iamrajyadav10-FF5A36?style=for-the-badge&logo=instagram&logoColor=white)](https://www.instagram.com/iamrajyadav10/)
</div>

---

## Author & Maintainer

Created and maintained by **Raj Shekhar Yadav**  
- **Instagram:** [@iamrajyadav10](https://www.instagram.com/iamrajyadav10/)  
- **GitHub:** [https://github.com/Rajshekharyadav/CU-Clipping](https://github.com/Rajshekharyadav/CU-Clipping)  
- **Support via UPI:** `yadaraj52-2@oksbi`

---

## Key Features

- **Easy 4-Step Wizard Workflow:**  
  1. **Import** — Paste a YouTube/Twitch/Kick link or upload a local video (plus Batch Queue, Long Stream AI, Auto-Clip Creators, and Live Clipping).  
  2. **Format & AI** — Pick clip count (4+ clips), duration range, aspect ratio (`9:16`, `1:1`, `4:5`, `16:9`), resolution (up to 4K), and layout presets.  
  3. **Frame & Captions** — Draw Facecam & Gameplay boxes with live 9:16 preview, pick animated caption styles (GTA Neon, Impact, Hormozi, MrBeast, Clean), and choose language (Auto, Hinglish, Hindi, English, and 50+ more). Your framing and caption edits automatically apply to all 4+ clips.  
  4. **Style & Export** — Add optional post templates, backgrounds, logos, outro ribbons, and music beds, then export & download all 4+ clips in one click (automatically saved to **My clips**).
- **100% Local & Private:** No subscriptions, no watermarks, and no cloud uploads. Includes `onnx-asr` (`onnxruntime`) fallback alongside `faster-whisper` for reliable local transcription on Windows.

---

## Master Prompt
```powershell
Clone https://github.com/Rajshekharyadav/CU-Clipping.git, ensure Python and FFmpeg are installed, create `.venv` and install `requirements.txt`, then start `app.py` in the background (outside sandbox) and give me the local URL (http://127.0.0.1:8770).
```

## Quick Start (Windows)

```powershell
git clone https://github.com/Rajshekharyadav/CU-Clipping.git
cd CU-Clipping
.\run.ps1
```

Or run manually with your Python virtual environment:

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe app.py
```

Then open **http://127.0.0.1:8770** in your browser.

To use the phone remote, stop the app and run `.\run.ps1 -PhoneAccess` on the PC. Open the phone address and enter the PIN displayed in the app. Phone access exposes the app to the local network, so enable it only on a network you trust. The installed version also provides a “DigiRGCloud (phone access)” shortcut.

---

## License

MIT License — see [LICENSE](LICENSE).
