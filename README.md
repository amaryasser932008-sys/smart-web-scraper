<div align="center">

# 🕷️ Smart Web Scraper

**A powerful, browser-based product scraper with a beautiful UI — built for e-commerce intelligence.**

[![Python](https://img.shields.io/badge/Python-3.8%2B-blue?style=for-the-badge&logo=python)](https://python.org)
[![Flask](https://img.shields.io/badge/Flask-2.x-black?style=for-the-badge&logo=flask)](https://flask.palletsprojects.com)
[![DrissionPage](https://img.shields.io/badge/DrissionPage-Latest-orange?style=for-the-badge)](https://drissionpage.cn)
[![License](https://img.shields.io/badge/License-MIT-green?style=for-the-badge)](LICENSE)

</div>

---

## ✨ Features

- 🌐 **Real Browser Automation** — Uses Microsoft Edge via DrissionPage, bypasses most anti-bot protections
- 🤖 **Smart Auto-Extraction** — Automatically clicks through pagination and scrapes all pages
- 📜 **Auto Scroll** — Human-like scrolling to trigger lazy-loaded products
- 🔍 **Multi-Strategy Extraction** — Tries JSON-LD, JS window variables, Network interception, BeautifulSoup, and DrissionPage DOM — whichever works
- 🛍️ **AliExpress Support** — Dedicated parser for AliExpress API responses and `__NEXT_DATA__`
- 💰 **Smart Price Detection** — Regex-powered price extractor supports `$`, `€`, `£`, `EGP`, `SAR`, `AED`, and more
- 🔁 **Deduplication** — Hash-based dedup prevents saving the same product twice
- 📦 **Stock Status Detection** — Detects "In Stock" / "Out of Stock" from page text
- 🔎 **Search & Sort** — Filter by title or domain, sort by date or price
- 📊 **Export to Excel** — Styled `.xlsx` export with one click
- 🗑️ **Bulk Delete** — Select and delete multiple products at once
- 🔒 **Session Persistence** — Browser profile saves cookies between sessions (no re-verification)
- ⏱️ **Auto Shutdown** — Server shuts down automatically after 2 hours of inactivity

---

## 🖥️ Tech Stack

| Layer | Technology |
|-------|-----------|
| Backend | Python, Flask |
| Browser Automation | DrissionPage (Chromium/Edge) |
| HTML Parsing | BeautifulSoup4, lxml |
| Database | SQLite (WAL mode) |
| Export | openpyxl |
| Frontend | Vanilla JS, CSS3 |

---

## 🚀 Getting Started

### Prerequisites

- Python 3.8+
- Microsoft Edge installed at the default path
- Git

### Installation

```bash
# 1. Clone the repo
git clone https://github.com/YOUR_USERNAME/smart-web-scraper.git
cd smart-web-scraper

# 2. Install dependencies
pip install -r requirements.txt

# 3. Run
python app.py
```

The app will automatically open at `http://127.0.0.1:5000` in your browser.

---

## 📖 How to Use

1. **Enter a URL** — Paste any e-commerce product listing page
2. **Open Browser** — Click "Open Browser", a real Edge window will launch
3. **Choose extraction mode:**
   - `Extract Current Page` — Scrapes whatever is currently visible
   - `Auto Scroll` — Scrolls to the bottom and extracts all lazy-loaded products
   - `Auto Extract All Pages` — Clicks through all pagination automatically
4. **View Results** — Products appear in the dashboard in real time
5. **Export** — Click "Export to Excel" to download a styled `.xlsx` file

---

## 📁 Project Structure

```
smart-web-scraper/
├── app.py              # Flask server & API routes
├── scraper.py          # Core scraping engine
├── database.py         # SQLite database layer
├── requirements.txt
├── README.md
├── .gitignore
├── templates/
│   └── index.html      # Main UI
└── static/
    └── main.js         # Frontend logic
```

---

## ⚙️ Extraction Strategies (in order)

The scraper tries these strategies on every page and merges the results:

```
1. Network Response Interception  (XHR / Fetch)
2. AliExpress window variables    (runParams, __INITIAL_DATA__, etc.)
3. __NEXT_DATA__ JSON             (Next.js sites)
4. JS State Variables             (__INITIAL_STATE__, __PRELOADED_STATE__)
5. JSON-LD Structured Data        (<script type="application/ld+json">)
6. BeautifulSoup DOM Parsing      (product cards, links, images)
7. DrissionPage Live DOM          (fallback for dynamic content)
```

---

## 🛡️ Anti-Bot Handling

- Randomized User-Agent rotation
- Human-like scroll behavior with randomized step sizes and pauses
- Stealth JS patches (removes `navigator.webdriver`, fakes WebGL, Canvas fingerprint)
- Persistent browser profile to retain Cloudflare clearance cookies

> **Note:** For sites with Cloudflare Turnstile, complete the checkbox manually on first visit — the session is saved automatically afterward.

---

## 📦 Requirements

```
flask
beautifulsoup4
lxml
drissionpage
openpyxl
```

Install with:
```bash
pip install -r requirements.txt
```

---

## 🗺️ Roadmap

- [ ] Support for Firefox via DrissionPage
- [ ] Scheduled / recurring scrapes
- [ ] Product price change tracking
- [ ] Proxy support
- [ ] Docker image

---

## 📄 License

MIT License — see [LICENSE](LICENSE) for details.

---

<div align="center">
Made with ❤️ — contributions welcome!
</div>
