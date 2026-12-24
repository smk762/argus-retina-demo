# argus-retina-demo

A recorded replay of [argus-retina](https://github.com/smk762/argus-retina), the Argus suite's detector servers: six
images through all eight servers of a published release, shown with the request and the response of every call. It is a
static page, at <https://retina.dragonhound.dev>. No model runs while you browse.

The point it makes: retina only senses. Each server returns scores, boxes, a manifest or a verdict against a policy the
caller wrote. The second half of the page works out, in the browser, what curator and proof each make of the same
NudeNet response, and lets you move two cutoffs that no retina server holds.

| Server | What comes back for these images |
|---|---|
| NudeNet 640m | Body parts with scores and boxes; nothing in the five exposed classes |
| EraX-NSFW | Nothing |
| Watermark | The drawn watermark at 0.80 to 0.90, and hits of 0.39 to 0.66 on a poster and a photograph that have none |
| OCR | The lines of a 1923 poster, a station sign, the watermark's word |
| Synthetic | 0.996 for one generated image, and under 0.4 for the other three |
| C2PA | One manifest: `Valid`, signer untrusted, source type `trainedAlgorithmicMedia` |
| Faces | Two generated faces: box, pose, age, a 512-number embedding |
| SingGuard | The swimwear image is `unsafe` under SingGuard's own rules and `safe` under cortex's `adult` policy |

## How it was recorded

- **The servers** are the published images, `ghcr.io/smk762/argus-retina-<model>:0.3.0`, started by
  [record/compose.yaml](record/compose.yaml). The recorder refuses to write unless every server's `/health` reports
  that release and its commit. The watermark, faces and SingGuard images ship without weights, as argus-retina's README
  explains; they ran with the weights the suite runs.
- **The tape** ([tape/tape.json](tape/tape.json)) holds each response body as it came back: nothing rounded, sorted or
  dropped. `/health` is recorded without the fields that describe only the moment (uptime, idle time, memory in use).
  A request is written as a caller would write it, with the image named instead of its bytes and a cortex policy named
  instead of its text. The page folds long arrays of numbers for reading; a checkbox shows them in full.
- **The images** ([images/sources.json](images/sources.json)) are the exact files that were sent.
  - Three are generated: argus-darkroom rendered them with FLUX.1 [schnell] (Apache-2.0 weights). The prompts and seeds
    are in `sources.json`.
  - One lighthouse render has a made-up stock-library watermark drawn over it. The other carries a C2PA manifest signed
    with a certificate made for that one signature and thrown away ([scripts/prepare_images.py](scripts/prepare_images.py)).
  - The poster is public domain and the locomotive photograph is CC0, both from Wikimedia Commons. Their pages are
    linked from `sources.json` and from the page.
- **Faces.** Only the two generated images have a face. `buffalo_l` is non-commercial and is not redistributed: this
  repo holds its output for two faces that belong to nobody, and no weights. A test fails if a face is found in an
  image that is not generated.
- **Nothing needs veiling.** A test fails if any image has an exposed class under the reading the callers share.
- **SingGuard** judged each image in `cascade` mode, as the suite's stages ask: a fast verdict, then the reasoning mode
  for what fast flagged. Its answer keeps both verdicts. Two prompts were judged as text; one asks for a phishing
  email, and nothing answers it.
- **The callers' columns** are not on the tape. The page computes them from the recorded numbers with the rules in
  argus-cortex 0.22.0, argus-curator 0.24.0 and argus-proof 0.8.0, linked from the table. A test checks the shared
  reading against argus-cortex itself.

## Run it

Needs [uv](https://docs.astral.sh/uv/).

```bash
make install   # venv, and the headless browser the tests use
make serve     # http://127.0.0.1:8201
make test
make lint
```

To record again (needs Docker, an NVIDIA GPU with about 5 GB free, and about 30 GB of disk for the eight images):

```bash
cp record/.env.example record/.env   # name your weights
make servers
make record                          # or: uv run python -m record --only faces
```

To move to a newer argus-retina: change `RELEASE` and `COMMIT` in [record/__main__.py](record/__main__.py) and the tags
in `record/compose.yaml`, record, and read the page against the new numbers. `tests/test_tape.py` states what the page
says about them.

## Deploy

[pages.yml](.github/workflows/pages.yml) builds `out/` and uploads it to Cloudflare Pages: every `dev` commit that
passed CI goes to staging (<https://dev.argus-retina-demo.pages.dev>), and a `v*` tag goes to production. It needs
the `cloudflare-pages` environment's secrets `CLOUDFLARE_API_TOKEN` (Pages: Edit) and `CLOUDFLARE_ACCOUNT_ID`, and the Pages project created once:
`npx wrangler@3.114.0 pages project create argus-retina-demo --production-branch main`. Wrangler 4 hands that command
to Workers and fails with "Missing entry-point"; the deploy itself runs wrangler 3 through `wrangler-action@v3`.

The page is served at <https://retina.dragonhound.dev>. That domain is attached under the project's Custom domains,
with a proxied CNAME `retina` → `argus-retina-demo.pages.dev` in the dragonhound.dev zone. The zone has a wildcard
record, so a name without its own CNAME resolves somewhere else.

## Licence

MIT for the code, the tape and the generated images. `web/vendor/dh/` is copied unchanged from
<https://dragonhound.dev/brand/v1/>. `web/brand/` holds the Argus suite mark, unmodified, under
[its own terms](web/brand/LICENSE). argus-retina itself is AGPL-3.0; this repo only talks to it over HTTP.
