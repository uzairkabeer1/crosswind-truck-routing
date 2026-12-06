# Crosswind: weather-aware truck routing

A React and Django app that helps a truck driver pick a route by looking at the
weather the truck will actually drive through.

You enter an origin, a destination, a departure time and the load weight. The app
finds up to three routes, drops a checkpoint every 10, 25 or 50 miles, and reads the
forecast for each checkpoint at the hour the truck gets there. Each checkpoint gets a
risk level from the wind, rain, snow and load rules in the brief. The app then ranks
the routes and says which one to take and why. The map shows the routes, the
checkpoints and a weather heatmap of the corridor with a 0 to 48 hour slider.

Live app: https://crosswind-truck-routing.vercel.app

## Run it locally

You need Python 3.11 or newer and Node 18 or newer. There are no API keys to set up.

Start the API on http://127.0.0.1:8000:

```bash
cd backend
python -m venv .venv
.venv/Scripts/activate          # macOS and Linux: source .venv/bin/activate
pip install -r requirements.txt
python manage.py runserver
```

Start the web app in a second terminal:

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:5173. Vite proxies `/api` to Django, so there is nothing else
to configure. "Use example trip" fills in Denver to Salt Lake City if you want to see
it working quickly.

To check the code:

```bash
cd backend && python manage.py test     # 58 tests, none of them touch the network
cd frontend && npm run build            # type-check and production bundle
```

## Deploying

There are two setups in the repo.

Vercel is what the live link uses. `vercel.json` builds the React app as static files
and runs Django as one Python function (`api/index.py`) behind `/api/*`. Import the
repository in Vercel, or run `npx vercel --prod` from the root. Set `DJANGO_DEBUG=false`
and a `DJANGO_SECRET_KEY` in the project's environment variables.

Render runs it as a single web service where Django also serves the built React
files through WhiteNoise. `deploy/render.yaml` is the blueprint for that (give Render
that path when you create the blueprint). On any other host,
run `./build.sh` and then `gunicorn config.wsgi --chdir backend --timeout 120` with the
variables from `backend/.env.example`.

## How the code is laid out

```
frontend/  React, TypeScript and Leaflet, built with Vite
backend/   Django and Django REST Framework, no database
  planner/services/
    geocoding.py       place search (Photon)
    routing.py         three distinct routes (Valhalla truck profile, OSRM for long hauls)
    checkpoints.py     checkpoints every 10, 25 or 50 miles, each with an ETA
    weather.py         hourly forecasts (Open-Meteo)
    risk.py            the risk table and the load rules
    recommendation.py  ranking and the reason given for it
    heatmap.py         the weather grid for the corridor
    plan.py            calls the others and builds the API response
api/index.py           entry point for Vercel
```

| Endpoint | What it returns |
| --- | --- |
| `GET /api/geocode/?q=` | Place suggestions for the two address fields |
| `POST /api/plan/` | Routes, checkpoints, risk, the recommendation and the heatmap |
| `GET /api/health/` | `{"status": "ok"}` |

The backend keeps no state. It caches third-party responses in memory for 30 minutes
and that is all.

### Routes

I ask Valhalla for a truck route with alternates. It often returns fewer than three,
so the rest are found by routing again with different preferences (avoid highways,
avoid tolls, shortest), and if that is still not enough, by routing through a point
pushed sideways from the fastest route. A candidate only counts if it shares less than
80% of its road with every route already accepted and takes no more than 1.6 times as
long as the fastest. If there really are fewer than three distinct routes, the app
shows what it found and says so.

### Checkpoints and ETAs

Every route has a checkpoint at the origin, one at each interval, and one at the
destination. The routing engine gives drive time per road segment, so the ETA of a
checkpoint is the departure time plus the drive time to that mile. The forecast is
read for that place at that hour. Wind is interpolated between the two surrounding
hours. Rain and snow are the totals for the clock hour the truck is there, which
Open-Meteo already reports in inches per hour.

A checkpoint stands for the road halfway back to the previous checkpoint and halfway
on to the next. That way the miles at each risk level always add up to the length of
the route.

### Risk rules

| Condition | Low | Moderate | High | Severe | No Travel |
| --- | --- | --- | --- | --- | --- |
| Wind (mph) | under 25 | 25-34 | 35-44 | 45-54 | 55 or more |
| Rain (in/hr) | under 0.10 | 0.10-0.25 | 0.25-0.50 | 0.50-1.00 | over 1.00 |
| Snow (in/hr) | under 0.5 | 0.5-1.0 | 1.0-2.0 | 2.0-3.0 | over 3.0 |

The load rules sit on top of the wind column:

- 55 mph or more is No Travel for any load.
- 45-54 mph with more than 30,000 lb is No Travel.
- 35-44 mph with more than 40,000 lb is Severe.

A checkpoint takes the worst of its wind, rain and snow levels. The rules are in
`risk.py`, and `tests/test_risk.py` checks every boundary value.

### Recommendation

Routes are compared in this order: fewest Severe miles, then fewest High miles, then
lowest average risk, then shortest travel time. The app tells you which of those
decided it and how much time the choice costs against the fastest route.

### Heatmap

The backend lays a grid over the corridor, keeps the cells near any of the routes,
and returns wind, rain, snow and risk for each cell for 49 hourly frames starting at
the departure hour. The grid is regular in Web Mercator, which is the projection the
map uses, so the browser can draw a frame as one small canvas stretched over the map.
Moving the slider repaints that canvas and nothing else, which took about 8 ms per
frame on my laptop. A blue marker shows where the truck is on the selected route at
the slider's hour.

The play button loops over the drive itself. Dragging the slider reaches the full
48 hours.

## Decisions I made where the brief was silent

No Travel is ranked above Severe. The brief says to rank by Severe miles first and
does not mention No Travel miles. Taken literally, a route you cannot drive could
beat one that is only Severe, so I compare No Travel miles before anything else. If
the best route still crosses Severe or No Travel weather, the app shows a warning
with the recommendation.

Band edges. The table's bands share end values: 0.25 in/hr ends Moderate and also
starts High. No Travel is written as strictly "over 1.00" and "over 3.0", so I put a
shared rain or snow value in the lower band. Wind bands start at their lower number,
so 35.0 mph is High.

Wind means sustained wind at 10 metres. Gusts are shown but do not change the risk.

Ties. Values are rounded before they are compared (0.1 mile, 0.01 risk, 1 minute).
Without that, a difference of a few feet of Moderate road would decide the result and
travel time would never matter.

Heatmap hours count from the departure hour and not from now, so the slider follows
the trip.

Times are shown in the viewer's time zone. The form says which one.

ETAs assume the truck does not stop. Rest breaks are not modelled, and trips longer
than 11 hours of driving get a note about it.

Departure can be up to 12 days ahead. The forecast runs 16 days, and a trip needs its
drive time plus the 48 hours of heatmap after it leaves.

Trips a truck cannot drive. A router never says "you can't get there". It moves each
end to the nearest road it can use, so California to Iran came back as a route that
started in Portugal. I now compare where the route really starts and ends with what
was asked. If an end has moved 500 miles or more it has crossed an ocean, so the app
refuses the trip and says the load would have to go by sea or air, which is outside
what this planner does. If it has moved more than 30 miles but less than that, the
point is on land with no road nearby, and the app asks for a town or an address. I did not add ship routes: the brief is about a truck driver choosing a road.

The place search does not offer whole countries or states. "Canada" resolves to a
point in the Northwest Territories about 100 miles from any road, so the search asks
for a city or address there.

Trips that cross a border by road (Seattle to Vancouver, say) are planned as normal,
with a note that border waits, customs and permits are not in the drive times.

## Known limits

- The public Valhalla server refuses trips longer than about 930 miles. Longer trips
  use OSRM, which has no truck profile. I cap its speeds at 65 mph and the app shows a
  notice when this happens.
- Open-Meteo's free tier allows roughly 600 forecast locations a minute. One plan uses
  300 at most. On very long trips sampled every 10 miles, neighbouring checkpoints
  share a forecast location, though each is still read at its own ETA. If the limit is
  hit the request waits and retries, then reports that the weather service is busy.
  Setting `OPEN_METEO_API_KEY` removes the limit.
- On Vercel each function instance has its own cache, so a repeated request can be
  slower than it is locally.
- Routing, geocoding and weather all come from free public servers meant for light
  use. Their URLs can be changed with environment variables.
- I only saw Low and Moderate weather while testing against live forecasts. High,
  Severe and No Travel are covered by the unit tests with made-up forecasts.
