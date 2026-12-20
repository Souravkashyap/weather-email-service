# Daily weather email service: design

## 1. The problem and what was built

The brief asks for a service that fetches a forecast for a latitude and longitude and emails it, plus a design for running it daily on serverless infrastructure.

I built a Python service that runs in Docker on a laptop. Once a day it fetches current conditions and a 5-day forecast, draws three charts, builds an HTML email with a plain-text copy, and sends it over SMTP. By default it uses Open-Meteo (no key) and Mailpit (a local inbox), so it needs no accounts. Setting `OPENWEATHER_API_KEY` switches the weather source to OpenWeather, and the `SMTP_*` variables switch from Mailpit to a real mail service (Resend was used for the real send). The code is one package, `weather_app/`, shared by the scheduler and the notebooks.

| Brief item | Where | Status |
|---|---|---|
| Python for weather and email code | `weather_app/` | Done |
| Free weather API, forecast for a lat/long | `weather_app/weather.py` (OpenWeather, Open-Meteo) | Done; both run against the live APIs (section 6) |
| Anaconda, virtualenv or Jupyter setup | JupyterLab in the same Docker image (`make notebooks`) | Done, with Docker instead of Anaconda |
| Notebook 1: lat/long in, report and charts out | `notebooks/notebook_1_sourav_kashyap.ipynb` | Done |
| Notebook 2: send-email function, reasons, production changes | `notebooks/notebook_2_sourav_kashyap.ipynb`, sections 3 and 7 below | Done |
| Notebook 3: lat/long and email at the top, runs and sends | `notebooks/notebook_3_sourav_kashyap.ipynb` | Done |
| Serverless automation with a diagram | Section 7, `docs/aws-production.svg` | Recommendation only, nothing deployed |
| Terraform from VPC to function | None | Not included |
| Bonus: LLM weather bot | `weather_bot/`, section 8 | Done, with a local model |

**Scope decision.** No AWS or GCP account was available to me, so nothing is deployed to a cloud. The service runs locally in Docker, and the AWS part of the brief is a written recommendation. The Terraform deliverable is not included. The LLM bonus runs locally too, with a small open model instead of a hosted one.

`make up` starts Mailpit and the scheduler (inbox at `http://localhost:8025`) and asks who gets the daily email, `make send` asks for an address and sends one email now, `make test` runs the tests, `make notebooks` starts JupyterLab, `make bot` starts the chatbot, and `make clean` removes only this project's Docker resources. The README has the rest.

## 2. Architecture

![Local architecture](architecture.svg)

One daily run:

1. The scheduler container wakes every 30 seconds and updates a heartbeat file. At start-up it reads the last sent date from the state volume. The recipient is given at `make up` and is not stored in a file; without one, nothing is sent.
2. After `SEND_TIME` (default 07:00 Asia/Kolkata), if today is unsent, it calls the job. If the container was down at `SEND_TIME`, it sends on start-up, but only within `CATCHUP_HOURS` (default 6). After that the day is skipped. Yesterday's email is never sent late.
3. The job validates coordinates and recipient, then `get_weather` calls OpenWeather (two requests) if a key is set, otherwise Open-Meteo (one). Each request has timeouts and up to 3 attempts. The result is one `WeatherReport`: current conditions, up to 40 three-hour points, daily summaries.
4. The renderer draws three matplotlib charts, finds the watch-outs, and builds the subject, HTML and plain text.
5. The emailer builds a multipart message, connects (STARTTLS and login if configured), sends once and quits.
6. The scheduler writes today's date to the state volume (temporary file, then rename). On any failure it logs the error and retries in 15 minutes.

## 3. Key decisions

**Two weather providers behind one model.** I chose OpenWeather, as the brief suggests, and Open-Meteo, which needs no key; both become the same `WeatherReport`. The alternative was to use only one. With both, a reviewer can run the project without signing up, and OpenWeather is used as soon as a key is set. New OpenWeather keys can take up to two hours to work, and a 401 says so. Open-Meteo's free API is for non-commercial use, so a commercial service needs their paid plan or another provider.

**3-hour grain.** Every point is a 3-hour window. Temperature, wind and cloud are values at the window's end. Rain is the total over the three hours ending then. For Open-Meteo, rain probability and gusts are the highest of the three hourly values; OpenWeather's are used as given. OpenWeather's free forecast is 3-hourly, so that is the common grain. Open-Meteo's hourly rain describes the preceding hour, so I sum three hours; taking one value would undercount by about two thirds. OpenWeather's `rain.3h` is documented only as "rain volume for last 3 hours". I read it as the 3 hours ending at the timestamp. That is an assumption. The grids differ: OpenWeather windows end on UTC 3-hour boundaries (14:30, 17:30 in IST), Open-Meteo's on local hours.

**SMTP, Mailpit locally, a real mail service by configuration.** I chose `smtplib` on port 587 with STARTTLS and certificate checking. Alternatives were the Gmail API (OAuth setup), a hosted email API, or SES from day one (needs AWS). The same code has sent through Mailpit and Resend, and only the settings changed. Gmail and SES also offer SMTP with STARTTLS on port 587, so they should need only settings too. No real mail goes out by default. Port 465 is not supported.

**Charts by Content-ID.** The PNGs travel inside the message and the HTML refers to `cid:...`. Alternatives were `data:` URIs (Gmail does not render them), hosted images (need public storage), or plain attachments. The cost is size: three PNGs in one sample email were about 136 KB.

**A scheduler container, not cron.** Host cron means installing something on the machine. Cron in a container has no catch-up or "sent today" memory. Airflow is more than one daily task needs. A small Python loop gives time zones, catch-up and a marker, and its decisions are plain functions with unit tests. The cost is a long-running process that must run as a single copy.

**One shared image.** Scheduler, one-off job, tests and JupyterLab use one image, so the tested code is the running code. The image carries pytest and JupyterLab; production would be slimmer.

**A package shared by notebooks and scheduler.** The notebooks import `weather_app` instead of copying logic, so they cannot drift from what the scheduler sends. The Jupyter container mounts the project folder, so edits show at once.

## 4. Failure handling

Delivery is **at-least-once**. `send_email` retries only while connecting, when nothing has been sent. Once sending starts it makes one attempt; if that fails midway it raises an error saying the message may or may not have been delivered. The scheduler then retries every 15 minutes until the catch-up window closes, so if the server had already accepted the message, the recipient gets a second copy. I chose a rare duplicate over a missing report.

| What goes wrong | What happens | How I would notice |
|---|---|---|
| Weather API timeout, 429 or 5xx | 3 attempts (waits 1 s, 2 s), then the job fails and the scheduler retries in 15 min | `ERROR` log: "send failed, will retry" |
| Weather API 4xx (for example a bad key) | Not retried in the job. The scheduler still retries every 15 min and fails the same way until fixed | Log line with the HTTP status |
| SMTP unreachable | 3 connection attempts (2 s, 4 s), then the scheduler retries | `ERROR` log |
| SMTP login rejected | Not retried in the job. The scheduler retries every 15 min: up to about 24 logins in 6 hours | Log: "SMTP login was rejected" |
| Connection drops while sending | One attempt. Possible duplicate on the later retry | Log: "may or may not have been delivered" |
| Container down at `SEND_TIME` | Sends on start-up inside the catch-up window, otherwise the day is skipped | Start-up log shows the next run; nothing flags a skipped day |
| Crash after sending, before the marker is written | After a same-day restart the email is sent again | Not detected |
| Marker cannot be written | Error logged, date kept in memory; a restart may resend | `ERROR` log |
| Loop stops updating its heartbeat | Healthcheck fails after 120 s; `docker ps` shows unhealthy | Docker does not restart an unhealthy container. `restart: unless-stopped` applies only when the process exits |
| Two schedulers on one volume | Not protected; both would send | Not detected |

Nobody is alerted today. Failures reach only the container logs and the health status. A healthy container proves the loop is alive, not that an email was sent.

## 5. Security and secrets

- Secrets come from environment variables, normally a `.env` file that is in `.gitignore` and `.dockerignore`, so it is neither committed nor baked into the image. Compose passes values at run time, so anyone with Docker access can read them with `docker inspect`.
- The SMTP password and API key are kept out of the settings `repr`, and error messages never contain them. OpenWeather takes its key in the query string, so the code never logs a URL or raw exception text. Tests check this.
- For real mail I used a Resend API key limited to sending, so a leaked key cannot read a mailbox. A Gmail app password would give access to the whole mailbox. STARTTLS verifies the server certificate.
- Inputs are validated: one plain recipient address, no newline in the subject. API text is HTML-escaped.
- Ports bind to `127.0.0.1` and Mailpit's SMTP port is not published. Mailpit's inbox has no authentication and JupyterLab uses a token (default `weather`), which is acceptable on a laptop only.
- Containers run as a non-root user, and dependencies are pinned to exact versions.

## 6. Testing

`make test` runs 124 tests with no network and no real model: 53 for the email service and 71 for the bot (section 8). The email tests cover both providers' normalisation and rain aggregation, retry rules, secrets staying out of messages, settings validation, email construction and header-injection checks, HTML escaping, and the scheduler's decisions (next run, due window, once per day across a restart, failed job leaves the day unsent, healthcheck). **Not covered:** the scheduler's main loop, the job end to end, a real SMTP server, and how the email looks in different mail clients.

**Manual verification, last updated 20 Dec 2026:**

| Check | Status |
|---|---|
| Open-Meteo to Mailpit: email with three inline charts | Verified |
| OpenWeather with a real key, Bengaluru: 40 forecast points, email in Mailpit with charts shown, key absent from the job output | Verified |
| OpenWeather, Singapore: 40 points, non-zero rain | Verified |
| Real delivery through Resend to a Gmail inbox: email arrived and the three charts showed inside it | Verified |
| Sending through Gmail's own SMTP server | **Not verified** |
| Meaning of OpenWeather's `rain.3h` window | **Assumption** |

In the OpenWeather run, current conditions for Bengaluru had no gust value though the forecast points did, so the email says "gusts not reported". For Singapore the two providers gave clearly different rain amounts. They are separate forecasts, and I do not claim they agree.

## 7. Moving to production on AWS

This is a recommendation. I have not built or deployed it.

![Recommended AWS design](aws-production.svg)

EventBridge Scheduler triggers a Lambda function daily. The function fetches the forecast, renders the email and sends it through SES. The weather key sits in SSM Parameter Store (or Secrets Manager), a DynamoDB conditional write is the "already sent" marker, failures go to a dead-letter queue, and CloudWatch alarms watch it.

- **Scheduler.** Cron with an IANA time zone, with daylight saving handled, and a dead-letter queue for failed invocations.
- **Lambda.** Reuse `weather_app` behind a thin handler. Lambda retries a failed asynchronous invocation twice (after 1 and 2 minutes), so the handler must be safe to repeat. matplotlib is heavy, so a container-image function may suit better than a zip.
- **SES.** Send through the SES API using the function's IAM role, so there is no SMTP password. A new account is in a sandbox: only verified recipients, 200 messages per 24 hours, 1 per second. Leaving it needs a request (AWS gives an initial response within 96 hours), a verified sender, and a bounce and complaint process.
- **Sent marker.** Key: location, recipient, local date. Write it with a "must not exist" condition, send, then mark it done. A claim that is never marked done expires after a few minutes, so a retry can take over from a run that died. This stops concurrent runs and retries after a success from double-sending. It does not remove the rare duplicate if the function dies after SES accepts the message.
- **Alerting.** Alarm on dead-letter queue depth and Lambda errors. Also publish a "reports sent" metric and alarm when it is missing at the expected time, which covers the silent case.
- **Secrets.** Standard SSM parameters have no additional charge. Secrets Manager costs $0.40 per secret per month and is worth it for rotation.

**The VPC question.** Lambda does not need a VPC to reach the weather API or SES: functions run in a Lambda-managed VPC with internet access by default. Attaching the function to my own VPC limits it to that VPC's resources. It then needs private subnets routed to a NAT gateway for the weather API, and a public subnet does not help. I would leave it out of a VPC. It is justified when the function must reach private resources (a customer database, an internal API), when policy demands controlled egress, or when the weather provider needs a fixed source IP (a NAT gateway has an Elastic IP). An SES interface endpoint can keep email traffic private, but the weather API is not an AWS service, so NAT would still be needed.

**Many customers and locations.** One schedule per time zone triggers a planner function that queues one SQS message per location (with a dead-letter queue). A worker fetches the forecast **once per location**, renders once, and sends to each recipient. Fetching per recipient would multiply provider calls by the recipient count. OpenWeather's free plan allows 60 calls per minute and 1,000,000 per month; Open-Meteo's free tier allows 600 per minute and 10,000 per day, for non-commercial use. At 1,000 locations and 2 calls each, the per-minute limit binds, not the monthly total, so I would cap worker concurrency.

**Cost estimate.** us-east-1, list prices, 730 hours per month, before free tiers. Assumptions: 1,000 locations, 5 recipients each, one email a day for 30 days, so 1,000 × 5 × 30 = 150,000 emails. A worker run takes 15 s at 512 MB (assumed, not measured). Each email carries 135,981 bytes of PNG (one sample).

| Item | Arithmetic | Per month |
|---|---|---|
| Lambda compute | 30,000 runs × 0.5 GB × 15 s = 225,000 GB-s × $0.0000166667 | $3.75 |
| Lambda requests | 30,000 × $0.20 per million | $0.01 |
| SES email | 150,000 ÷ 1,000 × $0.10 | $15.00 |
| SES message data | 150,000 × 135,981 B = 20.4 GB × $0.12 (assumes inline images count) | $2.45 |
| DynamoDB writes | 300,000 × $0.625 per million | $0.19 |
| Secret, 3 alarms, logs | $0.40 + 3 × $0.10 + 0.06 GB × $0.50 | $0.73 |
| Scheduler, SQS | Under the free tiers | $0.00 |
| **Total** | | **about $22.12** |

The Lambda free tier (1 million requests, 400,000 GB-s) would cover the Lambda lines. One location with one recipient (30 emails) costs $0.003 in SES and is otherwise inside the free tiers.

With a NAT gateway in one Availability Zone, add: 730 × $0.045 = $32.85 for hours, 730 × $0.005 = $3.65 for its public IPv4 address, and 27.2 GB (150,000 × 181,308 B, base64 size, if SES traffic goes through NAT) × $0.045 = $1.22 for data. That is **about $37.72**, taking the total to about $60, or about $96 with a NAT gateway in two zones. For the one-email-a-day prototype, NAT alone (about $36.50) would cost far more than everything else combined. Interface endpoints ($0.01 per hour per zone plus $0.01 per GB) do not remove the need for NAT.

Terraform is not included. The resources would be the schedule and role, function and role, parameter, DynamoDB table, queues, alarms and SES identity.

## 8. Weather bot (bonus)

A small chat page and JSON API (`make bot`, then http://localhost:8891). It takes a place name or coordinates, returns the same kind of forecast as the email, and answers follow-ups such as "will it rain tomorrow?" or "and in the evening?".

**The model never supplies a weather fact.** A language model can invent a plausible temperature, which is not acceptable for a weather alert. It does two language jobs, and code does the rest:

1. The model turns the message into a small form: is it about weather, which place, which topic, which day, which part of the day. Ollama forces the output to match a JSON schema, and code checks it again.
2. Code looks the place up (Open-Meteo geocoding), fetches the forecast with the same `get_weather` as the email, works out dates in the location's time zone, and picks the facts. A follow-up keeps the place, day and topic it does not name.
3. The model words those facts in a sentence or two. It does not see the user's message at this step.
4. Code checks that every number in the sentence is in the facts. If not, or if the model is down, the user gets a plain answer built by code, and the page says so.

For a bare place name, code writes the reply, because a full forecast should be exact.

**Model choice.** Ollama in Docker needs no API key and no account, so anyone can run it. I compared two models on the same questions. Both run on two CPU cores with 4 GB of memory for all of Docker.

| | Qwen 2.5 1.5B | Granite 4.1 3B (chosen) |
|---|---|---|
| Download | 1.0 GB | 2.1 GB |
| Median reply in its comparison run | about 2 s | about 3 s |
| Behaviour | Described a forecast of 0.0 mm as "light rain"; sent "Bengalore" to a town in Pakistan | Worded dry forecasts correctly; resolved "Bengalore" to Bengaluru |

Granite is Apache 2.0 licensed. It used about 2.5 GB of memory. `BOT_MODEL` switches the model.

**Results, 20 Dec 2026.** `make bot-eval` asks the running bot 21 questions: places, follow-ups, misspellings, off-topic questions, dates beyond the forecast and two prompt-injection attempts. All 21 passed with OpenWeather and with Open-Meteo. The median reply took about 2.5 s; the first took 13.5 s in one run because the model had to load. In one of those two runs the number check rejected one answer and the plain one was shown, as intended. This is a small set that I wrote and tuned against, so it shows the bot works, not how often it fails on new questions.

**Safety.** The model has no tools and the bot has no mail settings, so a message cannot make it send anything. The page shows all text as plain text. Message length, session count and session age are limited. The page is reachable only from this computer and has no login.

**Limits.** The number check does not catch a wrong word, or a right number put on the wrong day. One model request runs at a time, so it suits a demo, not many users. Conversations are kept in memory and lost on restart. The model server image is large (6.4 GB). In production I would use a hosted model behind the same two steps, and keep the number check.

## 9. Limitations and what I would do next

1. **Send from a verified domain.** Resend's shared test sender can only mail the account owner's own address, so other recipients need a domain with SPF, DKIM and DMARC.
2. **Alert someone when a day fails or is skipped**, rather than relying on logs.
3. **Support many locations and recipients.** Today there is one location, one recipient and one scheduler instance, set when the service starts.
4. **Make the sent marker safe across processes and crashes.** The file marker does not cover two schedulers or a crash between sending and writing it.
5. **Per-asset watch-out thresholds.** The levels (gusts of 15 m/s or more, 10 mm of rain in 3 hours, 35 °C or more) are illustrative defaults in `report.py`. Real ones depend on the asset and would come from the customer.
6. **Confirm OpenWeather's `rain.3h` meaning** against another source or their support.
7. **Test the scheduler loop and the full job.**
8. **Terraform and an AWS deployment.** This needs an account.

## Sources (prices and documentation checked 20 Dec 2026)

- Open-Meteo: https://open-meteo.com/en/pricing
- OpenWeather: https://openweathermap.org/price and https://openweathermap.org/forecast5
- Lambda and VPC: https://docs.aws.amazon.com/lambda/latest/dg/configuration-vpc.html and https://docs.aws.amazon.com/lambda/latest/dg/configuration-vpc-internet.html
- Lambda retries: https://docs.aws.amazon.com/lambda/latest/dg/invocation-async-error-handling.html
- Scheduler: https://docs.aws.amazon.com/scheduler/latest/UserGuide/schedule-types.html and https://docs.aws.amazon.com/scheduler/latest/UserGuide/configuring-schedule-dlq.html
- SES sandbox: https://docs.aws.amazon.com/ses/latest/dg/request-production-access.html
- Prices: https://aws.amazon.com/lambda/pricing/, https://aws.amazon.com/ses/pricing/, https://aws.amazon.com/vpc/pricing/, https://aws.amazon.com/dynamodb/pricing/on-demand/, https://aws.amazon.com/secrets-manager/pricing/, https://aws.amazon.com/cloudwatch/pricing/, https://aws.amazon.com/eventbridge/pricing/, https://aws.amazon.com/privatelink/pricing/, https://aws.amazon.com/systems-manager/pricing/
