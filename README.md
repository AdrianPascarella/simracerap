# SimRacerAP website

The public website of the [SimRacerAP](https://www.youtube.com/@simracerap) YouTube channel:
https://adrianpascarella.github.io/simracerap/

Plain HTML and one stylesheet: no build step, no dependencies and no JavaScript.

| File | What it is |
| --- | --- |
| `index.html` | Home page |
| `privacy.html`, `terms.html` | Privacy policy and terms of use |
| `privacidad.html`, `condiciones.html` | Old addresses of those two pages; they redirect |
| `404.html` | Shown for any address that does not exist |
| `favicon.svg` | Tab icon |
| `style.css` | The stylesheet every page shares |
| `_config.yml` | What GitHub Pages must not publish |

## Publishing

GitHub Pages serves the `main` branch, so a push to `main` publishes the site. Day-to-day work
happens on `dev`.

## Checks

Both need Python 3 and git, and nothing else.

```
python scripts/verify.py                      # before pushing; works offline
python scripts/check_published.py --wait 660  # after pushing to main
```
