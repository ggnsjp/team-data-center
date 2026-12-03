# Running the app in a container

[日本語](docker.ja.md)

This page is for whoever hosts the app (`app/streamlit_app.py`) on a machine of their own or on a rented server. The container can run always on with small limits, switch to full power for a demo, and be shown to others without opening a port.

The image holds the code and the Python packages of `uv.lock`, nothing else. Four things stay out of it, by `.dockerignore`: map data, results, keys and solver licences. The data lives in Docker volumes, prepared once. Keys are passed when the container starts.

## What you need

- Docker Engine with Compose v2.24 or later. On Linux, rootless Docker or Podman is preferred: a normal Docker daemon runs as root, and anyone in the `docker` group can act as root on the machine.
- About 2 GB of disk for the image and 1 to 2 GB for the data.
- For the data, the internet: OpenStreetMap (Nominatim and an Overpass server, see the README's quick start) and the area records of Hokkaido Electric Power Network.

## 1. Build

```
docker compose build
```

The image is `team-data-center:local`. It runs as its own user (uid 10001), never as root. HiGHS is the solver, with 2 threads per solve. With `HEATX_EXTRAS=gurobi` the optional Gurobi package is added (section 6).

## 2. Prepare the data (once)

The pages need the map data, the exports and the results of the README's quick start. There are two ways to put them into the volumes (`cache`, `raw`, `out`, `results`).

**Make them in the container.** This takes about half an hour on a large machine and downloads the map data and the area records. The `tools` service has no CPU limit and publishes no port.

```
docker compose run --rm --entrypoint sh tools deploy/prepare-data.sh
```

A single step can be run on its own, for example `docker compose run --rm tools scripts/export_siting.py`.

On a host that already has the data, the 3D map page needs only two steps: `docker compose run --rm tools scripts/export_heat_network_v2.py`, then `docker compose run --rm tools scripts/export_map.py` (it downloads GSI's building outlines once, 1-2 minutes, into the `cache` volume and writes `out/map/index.html`). The app picks it up on the next page load; no rebuild or restart is needed for the data, only for the new page code.

**Copy them from a checkout that already has them.** Run this in that checkout:

```
docker compose run --rm \
  -v "$PWD/data/cache:/src/cache:ro" -v "$PWD/data/raw:/src/raw:ro" \
  -v "$PWD/out:/src/out:ro" -v "$PWD/results:/src/results:ro" \
  --entrypoint sh tools -c 'cp -r /src/cache/. data/cache/ && cp -r /src/raw/. data/raw/ && cp -r /src/out/. out/ && cp -r /src/results/. results/'
```

## 3. Run it, always on

```
docker compose up -d
```

The page is at http://127.0.0.1:8501 **on that machine only**. The settings of `compose.yaml`:

| Setting | Value | Why |
|---|---|---|
| Port | `127.0.0.1:8501` | not reachable from the network; others reach the app through a tunnel or a VPN (section 5) |
| CPU | 2 CPUs (`cpus: "2"`); HiGHS 2 threads (`DCOPT_THREADS=2`) | other work on the machine keeps the rest. A waiting app uses almost no CPU; it works only while someone solves |
| Memory | 4 GB (`mem_limit`), 512 processes | the app holds about 1.3 to 2 GB once every page has been opened |
| File system | read-only, except the data volumes and an in-memory `/tmp` | a fault or an attack cannot change the code |
| Privileges | own user, all Linux capabilities dropped, `no-new-privileges` | nothing in the container can become root |
| Restart | `unless-stopped` | it comes back after a crash or a reboot |
| Logs | 3 files of 10 MB at most | an always-on app does not fill the disk |
| Browser | no developer menu, no tracebacks, no uploads, XSRF and CORS protection on (`deploy/run_app.py`) | visitors see generic error messages; details go to `docker compose logs` |

Solved plans are kept in the `cache` volume (`data/cache/warm_ishikari_plans`). A setting solved once loads at once, also after a restart.

**The question box** of the Warm Ishikari page needs a language-model key (`LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL`; README, "Live simulation"). Without it the page shows a hint in place of the box. Put the key in a file outside the repository, readable only by you (`chmod 600`), and name the file when you start:

```
HEATX_ENV_FILE=$HOME/.config/heatx/keys.env docker compose up -d
```

The key is then in the container's environment and nowhere else: not in the image, not in the repository, not in the logs. Use a key with a spending limit.

## 4. Demo mode: full power, and back

```
docker compose -f compose.yaml -f compose.demo.yaml up -d     # every CPU, every solver thread, 16 GB
docker compose up -d                                          # back to the small limits
```

The container restarts in a few seconds; the plans stay in the volume. With HiGHS and its time limits, a plan solved on 2 threads can differ slightly from one solved on all threads. The published tables come from saved results and do not change.

## 5. Showing it to others

- **Never open the port** to the network: do not change `127.0.0.1:8501` to `8501`. Two ways that open nothing on the machine:
  - a tunnel that the machine opens outward, such as Cloudflare Tunnel;
  - a VPN such as Tailscale.
- **Name the public host.** Set `HEATX_PUBLIC_HOSTS` to the host name the tunnel serves, for example `HEATX_PUBLIC_HOSTS=heatx.example.org docker compose up -d`. Streamlit accepts its WebSocket only from that name and from localhost. Without it, a page opened through the tunnel stays on its loading screen (the WebSocket is refused with 403).
- **Decide who sees it.**
  - For the team: put a login in front, with Cloudflare Access or Tailscale's access rules.
  - For everyone: only for as long as needed, for example during a demo, then close the tunnel.
  - A public page has no rate limit on the question box, so anyone with the address can use the key's quota. Either start without `HEATX_ENV_FILE` (no box), or use a key with a small spending limit.
- **Keep the container away from the rest of your network.** On a machine in a VPN with your other devices (Tailscale, for example), the container can reach them like any program on the machine. Use the VPN's access rules to keep it away from them.

## 6. Gurobi (optional)

Theme 1's model v2 and the renewable-matching page can use Gurobi instead of HiGHS; the other pages always use HiGHS through scipy.

```
HEATX_EXTRAS=gurobi docker compose build
GRB_LICENSE_FILE_HOST=/etc/heatx/gurobi.lic docker compose -f compose.yaml -f compose.gurobi.yaml up -d
```

Before you do, check four things:

- **The licence's terms.** Check whether they allow a solver behind an app that other people use.
- **Single-use licences.** Some licences allow one Gurobi session on the machine at a time, and refuse a second one even in the same process. The app would then collide with your own Gurobi jobs, and with two visitors solving at once.
- **Thread limits.** A licence can cap the threads (one tested was capped at 8).
- **The published numbers come from HiGHS.** Plans solved again with Gurobi can differ slightly; the app names the solver it used.

The licence file is mounted read-only. It must be readable by the container's user, for example `sudo install -m 0440 -o root -g 10001 ~/gurobi.lic /etc/heatx/gurobi.lic`. For an always-on app that others can reach, HiGHS is the safer choice: no licence secret sits on the server, and the numbers are the published ones.

## 7. Update, stop, remove

```
git pull && docker compose build && docker compose up -d      # new code; the data volumes stay
docker compose down                                           # stop; the data stays
docker compose down -v                                        # stop and delete the data volumes
```

Rebuild now and then, also without new code, so that the base image's security updates come in.

## 8. Checklist for an always-on host

- [ ] The app runs under a user without administrator rights (rootless Docker or Podman, or a user that is not in the `docker` group).
- [ ] The port is `127.0.0.1` only; others come through a tunnel or a VPN with a login.
- [ ] No keys and no licences in the image or the repository. The language-model key is in a mode-600 file and has a spending limit, or the question box is off.
- [ ] HiGHS, unless a Gurobi licence allows this use (section 6).
- [ ] The operating system installs its security updates, and the image is rebuilt now and then.
- [ ] The VPN's access rules keep the container away from your other devices.
- [ ] Public access is opened only for as long as needed, then closed.

## Troubleshooting

- **The page stays on its loading screen through the tunnel.** `HEATX_PUBLIC_HOSTS` does not name the host (section 5).
- **A page says its data is missing.** Prepare the data (section 2). app/README.md lists what each page needs.
- **Is it running?** Check `docker compose ps` (it shows "healthy" once the page answers) and `docker compose logs app`.
