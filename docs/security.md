# Security checks

The repository and its Releases are public. Anything pushed or uploaded can be copied within minutes, so the checks run
before publishing.

## What runs when

| When | What | How |
|---|---|---|
| Before you publish (by hand) | files, git history, database, security tests, `npm audit`, `pip-audit` | double-click `security-check.bat` |
| On every `git push` (after you turn it on) | the commits being pushed | `python scripts/secret_scan.py --install-hook` |
| Publishing the database | the copy in `dist/` is emptied of your watchlist and stored error messages, then scanned | `python scripts/publish_db.py` |
| Pull requests, pushes to `main`, Mondays 06:47 UTC | files, history, `npm audit`, `pip-audit` | `.github/workflows/security.yml` |

GitHub runs the Monday job only from `main`, and pauses it after 60 days without activity in the repository.

## Commands

```
python scripts/secret_scan.py                  files (tracked, and new ones that are not ignored)
python scripts/secret_scan.py --history        every version of every file in git
python scripts/secret_scan.py --db db/cti.sqlite
python scripts/secret_scan.py --install-hook   scan before every push (--remove-hook undoes it; Git LFS still runs)
python scripts/secret_scan.py --hash           the hash of a value, for .secret-scan-allow
npm audit --package-lock-only
```

A scan ends with 0 (clean), 1 (findings) or 2 (could not scan, which is not clean). It never prints a secret.

`pip-audit` is needed for the Python check on your computer:
`backend\.venv\Scripts\python -m pip install pip-audit`. Until then `security-check.bat` says SKIPPED, which means
"not checked".

What is looked for: the values of your own keys (from `.env`, `backend/.env` and the environment), private keys and
the token formats of common providers, everywhere; and in the project's own files also passwords written into code or
addresses, your home-folder path, and files such as `.env` or `*.pem`. `data/` and the database are other people's text,
so only your keys, private keys and token formats are looked for there.

The Monday `pip-audit` on GitHub checks the newest package versions a fresh install would get. Your own `backend/.venv` can be
older: only `security-check.bat` checks what is really installed on your computer.

A false alarm goes in `.secret-scan-allow` as `rule | file | hash of the value | reason`. Only for values that are not
secret, such as the documented local database password.

## If a key leaks

1. **Revoke it first**, on the site that issued it, and create a new one. This is the only step that protects you.
2. Put the new one in `.env` (which git ignores).
3. Then remove it from the files. **Deleting it from git is not enough**: it stays in history, in other people's
   clones and forks, and in caches.
4. Check the account for use you do not recognise.
5. If it was in a published database, delete that release asset and publish a clean one.

## Protections while the dashboard runs

A copy put online for others runs in a separate read-only mode: [`public-hosting.md`](public-hosting.md).

The dashboard is on your computer, but the web pages you visit and the feeds it reads are not yours.

- **Only your computer's names are answered**: `localhost`, `127.0.0.1` and `[::1]`, on any port. This stops a hostile
  web site from pointing its own name at your computer to read or change your watchlist ("DNS rebinding"). Anything else
  gets "400". Changes to the watchlist must also be JSON and must not come from another site.
- **Impossible values are refused**: dates outside 1970 to 2100 or that don't exist, huge numbers and very long text.
- **Feeds are treated as untrusted**: only `http` and `https` links are stored; feeds that declare XML entities or nest
  absurdly deep are refused, and one bad feed does not stop the others.
- **Feeds and link checks cannot reach your own network**: addresses on this computer or a private network are refused,
  also after a redirect. A compressed page is unpacked only up to a fixed size. One limit: a name that changes its
  address between the check and the connection is not caught.

Two settings, both in `.env` (see `.env.example`); restart the dashboard after changing them:

| Setting | Use it when |
|---|---|
| `ALLOWED_HOSTS=dashboard.lan` | you serve the dashboard under another name or address (comma separated) |
| `ALLOW_PRIVATE_FETCH=1` | a feed comes from your own network, such as a local RSS bridge |

`ALLOWED_HOSTS` is not a login. Adding a name does not make it safe to open the dashboard to others.

## Not covered

- **The dashboard has no login.** It listens on `127.0.0.1`, your computer only. Do not put the server on the open
  internet as it is, for example by changing that address, forwarding a port or using a tunnel.
- A key in an unusual format that is not one of your own settings can be missed. So can a `...KEY = "..."` value made
  of letters only.
- Commit messages, pull request text, screenshots and other images, and the contents of zip files are not scanned.
- Files stored with Git LFS are scanned as they are on disk; their old versions in history are only pointers.
- The audits know published vulnerabilities only. These checks are not a penetration test.
