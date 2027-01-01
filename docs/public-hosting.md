# Putting a read-only copy online

The dashboard on your computer is for you: it holds your watchlist and your keys, and it updates itself. What goes
online is a different thing: a **copy that can only be read**. If it is broken into, there is nothing secret in it,
it cannot be changed quietly, and you throw it away and start another.

Nothing here deploys anything by itself.

## Who can see what

| | Anyone online | You |
|---|---|---|
| Claims, actors, news headlines and excerpts, crime statistics, victim organisation names | yes | yes |
| STIX objects over TAXII, the JSON under `/api` | yes (read only) | yes |
| Your watchlist, API keys, `.env` | **not in the copy** | yes |
| Raw records as received, gangs' descriptions of victims, dark-web (`.onion`) addresses, Telegram links, stored error messages | **not in the copy** | yes |
| The names in e-mail addresses that gangs put in their posts' titles (`****@acme.com`) | **not in the copy** | yes |
| Web articles beyond their first 600 characters | **not in the copy** | yes |
| DeFiLlama hacks (its terms forbid republishing) | **not in the copy** | if you fetched them |
| `/docs`, the watchlist, adding or changing anything | no | yes |

"Victim names" in the header only hides names on a visitor's own screen. **Publishing the copy publishes the names.**
Before going live, check with your lab or school that this is acceptable, and that the licences allow it (EuRepoC, for
example, is for non-commercial use only; see `docs/datasets.md`).

## 1. Make the signing key (once)

The server only starts with a database you signed. Make the key yourself, on your own computer, in PowerShell:

```powershell
New-Item -ItemType Directory -Force "$HOME\dashboard-keys"
ssh-keygen -t ed25519 -C "dashboard signing" -f "$HOME\dashboard-keys\signing"
"owner namespaces=`"cybercrime-dashboard`" $(Get-Content "$HOME\dashboard-keys\signing.pub")" |
  Set-Content -Encoding ascii "$HOME\dashboard-keys\allowed_signers"
```

- **Give it a long passphrase** when asked. A key file without one can be used by anyone who copies it.
- `signing` is the **private** key. Keep it off GitHub, off the server, off shared drives and out of the project folder
  (this project folder may sit in Google Drive; `$HOME\dashboard-keys` should not).
- Keep an **offline backup** (a USB stick in a drawer), and the passphrase in a password manager.
- `allowed_signers` holds only the public half. The server gets a copy of this file, once, by hand.

## 2. Build, sign, check

From the project folder:

```powershell
backend\.venv\Scripts\python.exe scripts\build_public.py --out dist\public --sign "$HOME\dashboard-keys\signing"
backend\.venv\Scripts\python.exe scripts\verify_public.py dist\public --allowed-signers "$HOME\dashboard-keys\allowed_signers"
```

The first command only reads `db\cti.sqlite`. It prints what it removed, and stops without leaving a database if a
dark-web address or a key is still in the copy. It takes about half a minute and gives three files:
`cti-public.sqlite`, `MANIFEST.json` and `MANIFEST.json.sig`. Without `--sign` the build is unsigned and is refused.

The second command must say `ok`. Add `--min-built 2027-01-01` (the date of the oldest build you still accept) so that
nobody can put an old signed copy back.

## 3. Try it on your own computer

In a **new** PowerShell window (so that no key from another session is set):

```powershell
cd backend
$env:PUBLIC_MODE = "1"
$env:DATABASE_URL = "sqlite:///$((Resolve-Path ..\dist\public\cti-public.sqlite).Path -replace '\\','/')"
$env:ALLOWED_HOSTS = "localhost"
.venv\Scripts\python.exe -m uvicorn app.api:app --host 127.0.0.1 --port 8010
```

Open http://127.0.0.1:8010. It refuses to start, naming the setting, if something private is set (an API key, a
GitHub token, a Redis or Neo4j address), if `ALLOWED_HOSTS` is empty, or if the database is not a public build.
This way of running does **not** check the signature; run `verify_public.py` first.

## 4. Run it on a server (Docker)

Use a small server that does nothing else (2 GB of memory is plenty; the app itself used about 250 MB in a test). Log
in with SSH keys only, keep automatic security updates on, and put no GitHub token and no signing key on it.

Copy up the code (a clone of the repository), the three build files, and `allowed_signers`. Keep `allowed_signers`
outside the folder you upload builds into, so that an upload cannot replace it. Then, on a Linux server:

```sh
export PUBLIC_BUILD=/srv/dashboard/build
export ALLOWED_SIGNERS=/srv/dashboard/allowed_signers
export ALLOWED_HOSTS=dashboard.example.org
export MIN_BUILT=2027-01-01
docker compose -f docker-compose.public.yml up --build -d
docker compose -f docker-compose.public.yml logs app     # must show "ok: signed"
```

(In PowerShell the same are `$env:PUBLIC_BUILD = "..."` and so on.)

What the containers are allowed to do: the app runs as an ordinary user, on a read-only filesystem, with no Linux
capabilities, with memory and process limits, **with no way out to the internet**, and with the database mounted
read-only. Only nginx can reach it. nginx listens on `127.0.0.1:8080` and limits each visitor (20 requests a second
for `/api`, 2 for `/taxii2`).

**These container files have not been run yet** (Docker was off where they were written). The app inside them has
been; check the first start carefully.

## 5. Put Cloudflare (or the school's front end) in front

1. Serve it over HTTPS only. The simplest is a Cloudflare Tunnel: `cloudflared` on the server connects out to
   `http://127.0.0.1:8080`, and the server needs **no open web port** at all. With an ordinary proxied DNS record
   instead, run a TLS proxy in front of port 8080, set SSL mode to "Full (strict)", and let the firewall accept
   web traffic from Cloudflare's addresses only.
2. In `deploy/nginx.public.conf`, uncomment the block that takes the visitor's address from `CF-Connecting-IP`.
   Without it all visitors share one limit.
3. Add a cache rule for `/api/*`: "eligible for cache", using the origin's headers. Cloudflare does not cache JSON
   without one. The app asks for 10 minutes at the CDN, 1 minute for `/api/meta`.
4. Add a rate-limiting rule, and leave the DDoS protection on.
5. Turn **off** features that inject scripts (Rocket Loader, Web Analytics, email obfuscation): the page's security
   policy blocks them.
6. Protect the Cloudflare and hosting accounts with two-factor sign-in.

On the lab or school website, **link** to the dashboard. It refuses to be shown inside a frame.

## Updating

Refresh your own data as usual, build and sign again (step 2), upload the three files, then
`docker compose -f docker-compose.public.yml restart app`. After a restart, purge the CDN cache if the change cannot
wait ten minutes. Raise `MIN_BUILT` now and then.

## If something is hacked

| What was hacked | What the attacker gets | What to do |
|---|---|---|
| The public server | The public data, which anyone could already read. They can show visitors whatever they like from that server until you act. No keys, no watchlist, no way to sign a database. | Take it offline (DNS or tunnel). Do not clean it: delete it and make a new server. Clone the code again, upload your signed build and **your own** copy of `allowed_signers`. |
| The database file on the server was changed | The next start refuses it. A running app has already opened the old one, and root can get round the check. | As above. |
| The lab or school website | Nothing of the dashboard. They could change the link to point at a fake copy. | Tell the site's owner; check the link. |
| Your Cloudflare or hosting account | Where the name points, and what visitors see. | Reset the password and two-factor, revoke tokens, check DNS and rules, redeploy. |
| The GitHub repository or account | They can change the code, which the signature does not cover. | Do not rebuild the server from it until you have read the changes. Secure the account; see `docs/security.md`. |
| Your computer | The worst case: your data, your API keys, and the signing key file (still locked by its passphrase, unless they recorded you typing it). | Revoke API keys first. Make a new signing key on a clean computer, replace `allowed_signers` on the server, raise `MIN_BUILT`, rebuild from a database you trust. |

## What this does not protect against

- **Wrong data at the source.** A signature says the file is the one you built, not that a leak site, a feed or a
  dataset told the truth.
- **A compromised computer of yours**, or a malicious change to the code or to a Python package.
- **Someone with root on the server.** The signature is checked when the app starts, not on every request.
- **A large flood of traffic.** The limits keep the process alive; only the CDN or the host can absorb an attack.
- **Copying.** Everything shown can be downloaded. That is what publishing means.
- **Being busy.** The app computes 3 answers at a time. When 24 are running or waiting (`PUBLIC_MAX_ACTIVE`), further
  ones get "503, try again", and the page retries twice. Answers it already knows, and the pages themselves, still come.
