# Bridge Builder: a praylib + pyb2d3 demo

[![pages](https://github.com/DerThorsten/praylib-pyb2d3-demo/actions/workflows/pages.yml/badge.svg)](https://github.com/DerThorsten/praylib-pyb2d3-demo/actions/workflows/pages.yml)
[![play](https://img.shields.io/badge/play-in%20the%20browser-a6e22e)](https://derthorsten.github.io/praylib-pyb2d3-demo/)

**Play it in the browser: <https://derthorsten.github.io/praylib-pyb2d3-demo/>**

[![the game: a car on a truss bridge, colored by stress](screenshot.png)](https://derthorsten.github.io/praylib-pyb2d3-demo/)

A small bridge building game in one Python file ([game/main.py](game/main.py)):
[praylib](https://github.com/DerThorsten/praylib) (raylib + raygui) draws it and
handles the input, [pyb2d3](https://github.com/DerThorsten/pyb2d3) (box2d 3) does
the physics. The same code runs natively and in the browser.

Build a bridge while the world stands still, then send a car, a truck and a tank
over it. Joints break when their load exceeds their strength.

- **Build**: pick a material, drag from a dot. The erase tool or a right click removes.
- **Test**: the *Stress* view colors every part by its load (green to red).
- **Physics debug draw**: what box2d really simulates, drawn on top
  (a `pyb2d3.DebugDraw` implemented with praylib).

## Run it

With [pixi](https://pixi.sh):

```bash
pixi run start      # natively
pixi run serve      # build the web page (site/) and serve it on http://localhost:8000
```

## How the web page is made

`pixi run deploy` is one call of the tool shipped with praylib:

```bash
python -m praylib.deploy game --out site
```

It writes a static page into `site/`: the `game` folder, pyjs (CPython for
WebAssembly) and the praylib and pyb2d3 packages from
[emscripten-forge](https://emscripten-forge.org). What the page looks like is in
[game/deploy.json](game/deploy.json): the title, the extra packages, and the
canvas scaled to the window (`"canvas": "fit"`). The page is the game only, with
a loading bar and fullscreen; `pr.toggle_fullscreen()` (the *Fullscreen* button)
works in the browser too. Any static host serves it;
[.github/workflows/pages.yml](.github/workflows/pages.yml) publishes it on GitHub
Pages (set **Settings → Pages → Source** to **GitHub Actions**).

The only rule for code that should run in the browser: no loop of your own, but
`pr.set_main_loop_callback(frame)`.
