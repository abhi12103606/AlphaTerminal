# 📈 AlphaTerminal

> AI-powered Indian stock market chatbot — chat with your Groww portfolio, get live NSE/BSE analysis, global market cues, opening predictions & price alerts. Powered by Groq + Llama 3.3.

![Python](https://img.shields.io/badge/Python-3.8%2B-blue?logo=python)
![LLM](https://img.shields.io/badge/LLM-Llama%203.3%2070B%20via%20Groq-orange)
![Market](https://img.shields.io/badge/Market-NSE%20%7C%20BSE-green)
![License](https://img.shields.io/badge/License-MIT-lightgrey)

---

## ✨ Features

- **Portfolio Dashboard** — Live holdings with LTP, average buy price, P&L %, RSI, and BUY/SELL/HOLD signal per stock
- **Stock Technical Analysis** — RSI, MACD, SMA20/50/200, support & resistance, 52-week high/low
- **Live LTP Lookup** — Last traded price for any NSE/BSE symbol in real time
- **Global Market Overview** — US, Asian, European indices + crude oil, gold, silver, USD/INR
- **NSE Opening Prediction** — Pre-market gap-up/gap-down forecast from global cues & Nifty technicals
- **Sector Analysis** — IT, Pharma, Auto, FMCG, Metal, Realty, Energy, PSU Bank performance
- **ASCII Price Charts** — Terminal price charts with SMA20 overlay
- **Background Price Alerts** — Set price/RSI alerts; auto-checks every 5 minutes
- **Persistent Memory** — Chat history saved across sessions via SQLite
- **Browser UI** — Streamlit web interface (no terminal needed)
- **Guest Mode** — Works without Groww credentials for market data

---

## 🖥️ What You Need Before Running

### 1. Software Requirements

| Requirement | Version | How to Check |
|-------------|---------|--------------|
| **Python** | 3.8 or above | `python --version` |
| **pip** | Latest | `pip --version` |

> If Python is not installed, download it from [python.org](https://www.python.org/downloads/)

### 2. API Keys Required

| Key | Free? | Where to Get |
|-----|-------|-------------|
| **Groq API Key** | ✅ Yes, free | [console.groq.com/keys](https://console.groq.com/keys) |
| **Groww JWT Token** | ✅ Yes (need Groww account) | Groww App → Profile → Settings → Trade API → API Keys |
| **Groww Secret** | ✅ Yes | Same page as JWT token — copy at creation & save it |

> ⚠️ Groww JWT token **resets every day at 6:00 AM IST**. You need to refresh it daily.
> ⚠️ **Never share** your API keys with anyone.

---

## 🚀 Step-by-Step Setup & Run Guide

### Step 1 — Download the Project

Open your **Terminal** (Mac/Linux) or **Command Prompt / PowerShell** (Windows) and run:

```bash
git clone https://github.com/abhi12103606/AlphaTerminal.git
cd AlphaTerminal
```

> Don't have git? Click **Code → Download ZIP** on GitHub → extract it → open terminal inside that folder.

---

### Step 2 — Install All Dependencies

```bash
pip install -r requirements.txt
```

This installs everything at once — groq, growwapi, yfinance, nsetools, numpy, pandas, plotext, colorama, python-dotenv, apscheduler, and streamlit.

---

### Step 3 — Set Up Your API Keys

Copy the example env file:

```bash
# Mac / Linux
cp .env.example .env

# Windows
copy .env.example .env
```

Open `.env` in any text editor and fill in your keys:

```env
GROQ_API_KEY=your_groq_api_key_here
GROWW_API_KEY=your_groww_jwt_token_here
GROWW_SECRET=your_groww_secret_here
```

> ✅ Once set, you **never need to type your API keys again** — the app loads them automatically every time.

---

### Step 4 — Run the App

You have **two ways** to run AlphaTerminal:

---

#### ▶️ Option A — Terminal Mode (Command Line)

Best for developers and power users.

```bash
python chatbot.py
```

**Where to run this:**

| OS | How to open Terminal | Navigate to project |
|----|---------------------|---------------------|
| **Windows** | Press `Win + R` → type `cmd` → Enter | `cd C:\Users\YourName\Downloads\AlphaTerminal` |
| **Mac** | Press `Cmd + Space` → type `Terminal` → Enter | `cd /Users/YourName/Downloads/AlphaTerminal` |
| **Linux** | Press `Ctrl + Alt + T` | `cd /home/YourName/Downloads/AlphaTerminal` |

**What happens next:**
1. A disclaimer screen appears → type `I AGREE` and press Enter
2. If `.env` is set up, keys load automatically ✅
3. If no `.env`, you'll be prompted to enter keys manually
4. Optionally resume a previous chat session from memory
5. Start chatting!

---

#### 🌐 Option B — Browser UI (Streamlit)

Best for non-terminal users. Opens in your web browser automatically.

```bash
streamlit run chatbot.py
```

**Where to run this:** Same terminal/command prompt as Option A — just use `streamlit run` instead of `python`.

**What happens next:**
1. Your browser opens at `http://localhost:8501` automatically
2. Enter your Groq API key in the sidebar (or it loads from `.env`)
3. Set price/RSI alerts from the sidebar panel
4. Start chatting in the browser!

> If browser doesn't open automatically, go to `http://localhost:8501` manually.

---

## 💬 Example Queries

```
> What is my portfolio P&L?
> Analyse RELIANCE for me
> Show me a chart for GOLDBEES for the last 45 days
> Should I buy more TATSILV?
> What will happen when market opens today?
> Which sector is performing best right now?
> What is the live price of HDFCBANK and ICICIBANK?
> Set alert RELIANCE above 1500
> What are my active alerts?
> What did I ask you yesterday?
```

---

## 🔔 Price Alerts

Set alerts directly in the chat:

```
> Set alert HDFCBANK above 1800
> Alert me when NIFTY RSI goes below 35
> Show my active alerts
```

Alerts are checked automatically every 5 minutes in the background and printed when triggered.

---

## 🧠 Chat Memory

AlphaTerminal remembers your past conversations using a local SQLite database (`alphaterminal_memory.db`). On startup you can resume a previous session or start fresh — the bot will remember what you discussed before.

---

## 📁 Project File Structure

```
AlphaTerminal/
├── chatbot.py                  # Main application file
├── requirements.txt            # All Python dependencies
├── .env.example                # API key template — copy this to .env
├── .env                        # Your actual keys (never commit this to git!)
├── alphaterminal_memory.db     # SQLite chat memory (auto-created on first run)
└── README.md                   # This file
```

---

## ⚙️ Tools Available to the AI

| Tool | Description |
|------|-------------|
| `get_portfolio` | Live holdings, P&L, RSI, signals from Groww |
| `analyse_stock` | Full technical analysis for any NSE/BSE symbol |
| `get_ltp` | Live last traded price for one or more symbols |
| `get_market_overview` | Global indices, commodities, currency snapshot |
| `show_chart` | ASCII price chart with SMA20 overlay |
| `predict_opening` | NSE pre-market gap prediction from global cues |
| `get_sector_analysis` | NSE sector-wise performance ranking |
| `set_alert` | Set a background price or RSI alert |
| `list_alerts` | Show all active alerts |

---

## 🛠️ Tech Stack

| Component | Technology |
|-----------|-----------|
| AI Model | Llama 3.3 70B via [Groq](https://groq.com/) |
| Brokerage | [Groww Trade API](https://groww.in/trade-api) |
| Market Data | [yfinance](https://github.com/ranaroussi/yfinance) + [nsetools](https://github.com/vsjha18/nsetools) |
| Memory | SQLite (built into Python) |
| Alerts | [APScheduler](https://apscheduler.readthedocs.io/) |
| Browser UI | [Streamlit](https://streamlit.io/) |
| Charts | [plotext](https://github.com/piccolomo/plotext) |
| Numerics | NumPy, Pandas |

---

## ❓ Troubleshooting

| Problem | Fix |
|---------|-----|
| `ModuleNotFoundError` | Run `pip install -r requirements.txt` again |
| `Groww connection failed` | JWT token expired — get a new one from Groww (resets at 6 AM IST) |
| `No data found for symbol` | Use NSE trading symbol e.g. `HDFCBANK` not `HDFC Bank` |
| `streamlit: command not found` | Run `pip install streamlit` |
| Browser doesn't open | Go to `http://localhost:8501` manually |
| `.env not loading` | Make sure `.env` is in the same folder as `chatbot.py` |
| `python: command not found` | Try `python3 chatbot.py` instead |

---

## ⚠️ Disclaimer

This tool is for **educational and informational purposes only**. Nothing here constitutes financial advice or a buy/sell recommendation. Stock market investments carry risk — you may lose capital. Always consult a SEBI-registered financial advisor before making investment decisions. The developers are not liable for any losses incurred.

---

## 📄 License

MIT License — free to use, modify, and distribute.
