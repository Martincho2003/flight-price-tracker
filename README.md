# ✈️ Следене на евтини уикенд полети от София (SOF)

Автоматизиран Python скрипт, който проверява цените на директни двупосочни уикенд полети от **София (`SOF`)** за следващите **6 месеца**, разделя ги на **„Много добри“** (удобни часове) и **„Нормални“** и изпраща имейл **само при нови оферти или спад в цената**.

Всички показани цени и линкове за резервация са **директно от официалните сайтове на авиокомпаниите** (`ryanair.com`, `wizzair.com`).

---

## Основни възможности

- **График 4 пъти дневно (`Europe/Sofia`):** `08:00`, `10:00`, `18:00`, `21:00` българско време с автоматично справяне с лятно/зимно часово време (DST) чрез `ZoneInfo("Europe/Sofia")`.
- **Директни уикенд полети до 40 EUR (50 EUR за Испания) (отиване + връщане):**
  - **2 нощувки (1 раб. ден):** Петък → Неделя, Събота → Понеделник
  - **3 нощувки (2 раб. дни):** Четвъртък → Неделя, Петък → Понеделник, Събота → Вторник
- **Категоризация по часове:**
  - **⭐ Много добри:** Четвъртък/Събота сутрин (`05:00–10:00`) или Петък сутрин (`05:00–10:00`) / Петък след работа (`>= 17:00`) + късно връщане (`>= 17:00`).
  - **✅ Нормални:** Всички останали валидни оферти до `40 EUR` (`50 EUR` за Испания).
- **Комбинирани полети:** Бонус комбиниране на отиване с една авиокомпания и връщане с друга до същото летище (с отделни официални линкове).
- **Защита от спам:** История в `data/seen_flights.json` (чрез GitHub Actions Cache) — имейл се праща само при нова оферта или спад с поне `2 EUR` / `5%`.
- **Официални български празници:** Отбелязва празниците в датите на пътуването и коректно изчислява нужните работни дни отпуска.

---

## Локално стартиране

### 1. Инсталация
```bash
python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# Linux / macOS:
# source .venv/bin/activate

pip install -r requirements.txt
```

### 2. Тестов режим (`--dry-run`)
Изпълнява реално търсене, показва резултатите в конзолата и записва `preview_email.html`, **без да праща имейл** и без да променя историята:
```bash
python -m flight_tracker --dry-run
```

Полезни флагове:
- `--force-send` — игнорира историята и включва всички оферти
- `--lookahead-days 60` — тестване с по-кратък хоризонт
- `--preview-html my_preview.html` — избор на файл за HTML прегледа

### 3. Реално изпращане локално
Копирайте `.env.example` в `.env` и попълнете SMTP данните:
```env
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=your_email@gmail.com
SMTP_PASSWORD=your_16_char_app_password
RECIPIENT_EMAIL=recipient@example.com
```
След това стартирайте:
```bash
python -m flight_tracker
```

---

## Настройка на Gmail App Password

1. Включете **2-Step Verification** в Google акаунта си (Security).
2. Отворете **App passwords** в настройките на Google акаунта.
3. Създайте нова парола за приложение (напр. `Flight Tracker`) и копирайте 16-символния код за `SMTP_PASSWORD`.

---

## Качване в GitHub и автоматизация с GitHub Actions

1. Създайте ново GitHub хранилище и качете кода:
   ```bash
   git init
   git add .
   git commit -m "Initial weekend flight tracker"
   git branch -M main
   git remote add origin https://github.com/<your-user>/<your-repo>.git
   git push -u origin main
   ```
2. В GitHub отворете **Settings → Secrets and variables → Actions → New repository secret** и добавете:
   - `SMTP_HOST` (напр. `smtp.gmail.com`)
   - `SMTP_PORT` (`587`)
   - `SMTP_USER` (вашият Gmail адрес)
   - `SMTP_PASSWORD` (16-символният App Password)
   - `RECIPIENT_EMAIL` (имейлът, на който да пристигат офертите)
3. За ръчен тест влезте в таба **Actions → Weekend Flight Tracker (SOF) → Run workflow** (може да отметнете `dry_run` или `force_send`).

---

## Персонализиране (`config.yaml`)

В [config.yaml](config.yaml) можете лесно да променяте:
- `max_price_eur` (по подразбиране `40.0`)
- `max_price_by_country_eur` (по подразбиране `Spain: 50.0`)
- `lookahead_days` (по подразбиране `180`)
- `excluded_destinations` (напр. `["TLV", "DXB"]`)
- `good_times` (часовите граници за „Много добри“ оферти)
- `notifications.min_price_drop_eur` и `min_price_drop_pct`

---

## Стартиране на тестовете

```bash
python -m unittest discover -s tests -v
```
