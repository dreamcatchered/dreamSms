# dreamSms

SMS activation service with Telegram bot and REST API.

Buy virtual phone numbers and receive SMS activation codes directly in Telegram. Useful if you don't want to pay for real SIM cards for service activations. Integrates with dreamID SSO.

## Features

- Virtual number purchasing
- SMS code receiving via Telegram bot
- REST API for third-party integrations
- DreamID SSO authentication
- Admin dashboard

## Stack

![Python](https://img.shields.io/badge/Python-3776AB?style=flat&logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-000000?style=flat&logo=flask&logoColor=white)
![JavaScript](https://img.shields.io/badge/JavaScript-F7DF1E?style=flat&logo=javascript&logoColor=black)
![SQLite](https://img.shields.io/badge/SQLite-003B57?style=flat&logo=sqlite&logoColor=white)

## Setup

```bash
pip install -r requirements.txt
```

Set environment variables:
```env
BOT_TOKEN=your_bot_token
DREAMID_CLIENT_SECRET=your_sso_secret
ADMIN_ID=your_telegram_id
```

```bash
python bot.py
```

## Contact

Telegram: [@dreamcatch_r](https://t.me/dreamcatch_r)
