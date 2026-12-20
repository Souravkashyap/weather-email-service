# Weather email service

Give it a latitude and longitude. It fetches the weather forecast, builds an HTML
report with charts, and emails it. It can send one now, or one every day. There
are also three notebooks and a chatbot that answers weather questions.

Everything runs in Docker on your machine and is driven by `make`. No cloud
account, no API key and no settings are needed to try it.

Design and trade-offs: [docs/design.md](docs/design.md).

## Before you start

- **Docker Desktop**, installed and running. Check with `docker info`.
- **make**. It comes with the macOS command line tools and most Linux systems. On Windows, use WSL.
- Run every command from this folder, the one that contains the `Makefile`.

## Quick start

```
make up          # start the service; press Enter when it asks for an address
make send-test   # send one weather email to the local test inbox
```

Open http://localhost:8025 and read the email. That inbox is Mailpit, a test
inbox that runs in Docker. With no `.env` file, nothing is sent to a real inbox.

## All commands

`make help` prints a short version of this list.

### Email

| Command | What it does | When it worked |
|---|---|---|
| `make up` | Starts the test inbox and the daily scheduler. **Asks who gets the daily email**; press Enter for no daily email | `docker compose ps` shows `mailpit` and `scheduler` as healthy |
| `make up TO=you@example.com` | The same, without the question | The same |
| `make send` | **Asks for an email address**, then sends one weather email to it | The log says `sent weather report for ...` |
| `make send TO=you@example.com` | The same, without the question | The same |
| `make send TO=you@example.com LAT=51.5 LON=-0.12` | The same, for another place | The same |
| `make send-test` | Sends one to the test inbox only, whatever is in `.env` | The email is at http://localhost:8025 |
| `make logs` | Follows the daily scheduler's log (Ctrl+C to leave) | It shows `next run ...`, or `daily email is off` |

`make send` uses the mail server in `.env`. Without a `.env`, that is the test
inbox. With real mail settings, it sends a real email.

### Notebooks

| Command | What it does | When it worked |
|---|---|---|
| `make notebooks` | Starts JupyterLab | http://localhost:8890/lab?token=weather opens |
| `make notebooks-stop` | Stops JupyterLab | |

- `notebook_1_sourav_kashyap.ipynb`: weather report and charts. Set `LAT` and `LON` in the first code cell.
- `notebook_2_sourav_kashyap.ipynb`: the function that sends an email. Set `EMAIL_ID`.
- `notebook_3_sourav_kashyap.ipynb`: both together. Set `LAT`, `LON` and `EMAIL_ID` at the top and run all cells.

### Chatbot

| Command | What it does | When it worked |
|---|---|---|
| `make bot` | Starts the chatbot and its local language model | http://localhost:8891 opens |
| `make bot-stop` | Stops it and frees the memory (keeps the downloaded model) | |
| `make bot-logs` | Follows its log (Ctrl+C to leave) | |
| `make bot-eval` | Asks the running bot 21 test questions | The end says `21/21 passed` |

The first `make bot` downloads about 8.5 GB. The bot needs about 3 GB of memory;
4 GB for Docker in total is enough.

Try `Weather in Bengaluru`, then `will it rain tomorrow?`, then `and in the evening?`.
It covers the next 5 days. Every weather number comes from the forecast: the
model only reads the question and words the answer, and an answer with a number
that is not in the forecast is replaced by a plain one.

### Tests and cleanup

| Command | What it does | When it worked |
|---|---|---|
| `make test` | Runs the 124 automated tests | The end says `124 passed` |
| `make build` | Builds the Docker image without starting anything | |
| `make down` | Stops everything. Keeps the downloads and the "already sent today" marker | |
| `make clean` | Removes this project's containers, network, volumes, images and the chatbot's model | It lists what it removed |

`make clean` touches only this project, so other Docker projects are safe. It can
be run twice. It does not delete your files or `.env`. It leaves the shared
`python:3.12-slim` image and Docker's build cache.

## Settings

Settings are optional. To change any:

```
cp .env.example .env     # only if you have no .env yet; then edit it and run `make up` again
```

| Setting | Meaning | Default |
|---|---|---|
| `WEATHER_LAT`, `WEATHER_LON` | Place for the daily email | 12.97, 77.59 (Bengaluru) |
| `LOCATION_NAME` | Name shown for that place | Bengaluru for the default place |
| `SEND_TIME`, `TIMEZONE` | When the daily email goes out | 07:00, Asia/Kolkata |
| `CATCHUP_HOURS` | How late a missed daily email may still go out | 6 |
| `OPENWEATHER_API_KEY` | Use OpenWeather instead of Open-Meteo | empty |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_STARTTLS`, `SMTP_USER`, `SMTP_PASSWORD`, `MAIL_FROM` | Mail server and sender | the test inbox |
| `JUPYTER_TOKEN` | JupyterLab access token | weather |
| `BOT_MODEL`, `BOT_LLM_TIMEOUT`, `BOT_CACHE_MINUTES` | Chatbot model, seconds to wait for it, minutes to reuse a forecast | granite4.1:3b, 60, 5 |

There is no setting for the recipient. `make send` and `make up` ask for it, and it is not saved in any file.

`.env` holds secrets. Git and the Docker build ignore it, but a zip of this folder
would include it, so delete it before sharing.

### Send real email

Any mail service on port 587 with STARTTLS should work. **Resend** is the one that
was tested. It has a free plan and needs no domain:

1. Sign up at https://resend.com and create an API key with sending access.
2. Put this in `.env`, replacing the Mailpit lines:

   ```
   SMTP_HOST=smtp.resend.com
   SMTP_PORT=587
   SMTP_STARTTLS=true
   SMTP_USER=resend
   SMTP_PASSWORD=your-resend-api-key
   MAIL_FROM=onboarding@resend.dev
   ```

3. Run `make send` and type the address you signed up with.

Resend's test sender only delivers to the address you signed up with. To email
anyone else, verify your own domain with Resend and use it in `MAIL_FROM`.

Gmail's server (not tested) needs 2-Step Verification and an app password; the
settings are in `.env.example`.

### Use OpenWeather

Sign up at https://openweathermap.org and put `OPENWEATHER_API_KEY=your-key` in
`.env`. A new key can take up to two hours to work.

## The daily email

- `make up` asks for the address, because nobody is there to answer at `SEND_TIME`. It then sends one email a day to it, while Docker is running.
- The scheduler keeps that address until the next `make up` or `make down`. Running `make up` again asks again, and pressing Enter turns the daily email off.
- Starting with `docker compose up` instead of `make up` does not ask, so the daily email is off.
- It does not send twice on the same day after a restart.
- If it was off at `SEND_TIME`, it sends on start-up within `CATCHUP_HOURS`. So the first `make up` in the morning may send an email straight away. Later than that, it skips the day.
- If sending fails, it tries again every 15 minutes until that window closes. In rare cases this can send a duplicate.

## If something goes wrong

| What you see | What to do |
|---|---|
| `failed to connect to the docker API` or `Cannot connect to the Docker daemon` | Start Docker Desktop and wait until it is running |
| `No address given` | Type an address, or use `make send TO=you@example.com` |
| `not a valid email address` | Use one plain address, with no name or comma |
| `give --lat and --lon together` | Set both `LAT` and `LON`, or neither |
| `HTTP 401` from OpenWeather | Wrong key, or too new. Wait, or empty `OPENWEATHER_API_KEY` to use Open-Meteo |
| `SMTP login was rejected` | Check `SMTP_USER` and `SMTP_PASSWORD` |
| `sending failed` with code 550 from Resend | Resend refused the address. With its test sender, use the address you signed up with |
| The email did not arrive | If the log says `via mailpit`, it is at http://localhost:8025. Otherwise check Spam |
| `port is already allocated` | Another program uses port 8025, 8890 or 8891. Stop it, or change the port in `docker-compose.yml` |
| The chatbot's first answer is slow | Normal: the model is loading. Later answers took about 2 to 6 seconds in testing |

## For AI assistants

Follow these rules when you run this project for someone:

1. Work in this folder. Check `docker info` first. If it fails, ask the user to start Docker Desktop.
2. Start with `make up`, then `make send-test`. Without a terminal, `make up` does not ask and the daily email stays off. To turn it on, ask the user for an address and run `make up TO=<address>`; those emails are real if `.env` has real mail settings.
3. **Ask the user for the email address. Do not guess one.** Then run `make send TO=<address>`. Plain `make send` waits for typed input, and fails if there is no terminal.
4. `make send` sends a real email when `.env` has real mail settings. Use `make send-test` for trials.
5. `make logs` and `make bot-logs` never end. Use `docker compose logs --tail 50 scheduler` or `docker compose --profile bot logs --tail 50 bot`.
6. `make bot` downloads about 8.5 GB the first time. Tell the user before you run it.
7. Do not print `.env` or the output of `docker compose config`: both show secrets.
8. Ask before `make clean`. Never use `docker system prune`: it affects other projects.
9. After changing code, run `make test`. Commands return a non-zero exit code when they fail.

To ask the chatbot something without a browser:

```
curl -s http://localhost:8891/api/chat -H "Content-Type: application/json" \
     -d '{"message": "Will it rain in London tomorrow?", "session_id": null}'
```

Send the returned `session_id` with the next message to ask a follow-up.

## What is where

```
Makefile              all the commands above
docker-compose.yml    the services, ports and volumes
.env.example          every setting, with comments
weather_app/          the email service
  config.py             settings, validated
  weather.py            get_weather(lat, lon), from OpenWeather or Open-Meteo
  charts.py             the charts
  report.py             subject, HTML and plain text
  emailer.py            send_email(...) over SMTP
  job.py                fetch, render, send: one email
  scheduler.py          the daily loop
weather_bot/          the chatbot
  understand.py         reads the question (model, or word lists)
  places.py             finds the place
  facts.py              picks the forecast facts
  numbers.py            rejects answers with numbers not in the facts
  chat.py, app.py       one chat turn; the web page and API
notebooks/            the three notebooks, saved with outputs
scripts/              up.sh and send.sh (ask for the address), cleanup.sh
tests/                pytest
docs/                 design.md and the diagrams
```

The warning levels in the report (gusts of 15 m/s, 10 mm of rain in 3 hours,
35 °C) are examples, not customer limits. Open-Meteo's free service is for
non-commercial use.
