# CalTopo guide: placing pins for `powline add`

`powline add` stores your own spots in `~/.config/powline/zones.toml`. It measures each pin's elevation, slope and
downhill aspect with USGS EPQS, but the measurement only samples points 30 m around the pin. CalTopo's slope shading
is what you choose the pin with.

## Layer setup

1. Open [caltopo.com](https://caltopo.com) and pick **MapBuilder Topo** as the base layer.
2. Add the **Slope Angle Shading** overlay.
3. Add the **Shaded Relief** overlay, to read ridges, gullies and cliff bands.
4. Right-click a point to see its coordinates. Copy them as `LAT,LON` in decimal degrees, latitude first, for
   example `39.80355,-105.79124`.

## Slope Angle Shading colors

| Shading | Slope | Use in powline |
| --- | --- | --- |
| unshaded | <27° | Plan B timber, recon pins |
| yellow | 27°–29° | Plan B timber, recon pins |
| light orange | 30°–31° | Plan A |
| dark orange | 32°–34° | Plan A |
| red | 35°–45° | Plan A on its lower part only |
| purple | 46°–50° | cliffs: keep pins out from under them |
| blue | 51°+ | no pins |

## Plan A: the steep line

- Put the pin on orange or lower red shading.
- Keep it clear of purple cliffs overhead.
- The line needs a clean fall line out to a plowed winter road.
- `powline add` warns when Plan A measures under 28° (use `--recon`, or move the pin onto an orange 30°–34° pitch)
  or over 45° (likely cliffs).

## Plan B: the fallback for Considerable and above

- Put the pin in unshaded or yellow timber, strictly below treeline.
- Nothing 30° or steeper may connect to it from above: zero orange, red or purple start zones overhead.
- `powline add` warns when Plan B measures 30° or more, or sits at or above the region's treeline.

## `--recon`: conditions tracking

- One pin on unshaded or yellow ground, under 30°. No Plan B.
- Use it to follow snow, wind, SWE and danger at a spot you don't plan steep lines on.
- `rank` shows it as `Recon (<30°)`, and `plan` writes the conditions, parking, beta and check-in text without
  Plan A or Plan B advice. It falls back to NO TOUR at High or Extreme danger, or when the CAIC rating is missing or
  expired.

## Examples

```sh
uv run powline add                                    # asks for everything
uv run powline add --name "Current Creek" --plan-a 39.80355,-105.79124 --plan-b 39.81172,-105.77889 \
  --approach-mi 1.5 --beta "Park at the summit lot"
uv run powline add --name "Trailhead meadow" --plan-a 39.79,-105.77 --recon
```

Edit or delete entries in `zones.toml` directly; `POWLINE_ZONES_FILE` points powline at another file.
