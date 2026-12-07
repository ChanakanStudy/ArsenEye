# ArsenEye

## Product

ArsenEye is a screening system for inorganic arsenic in surface water from Northern Thailand (Kok, Sai and Ruak rivers). One water sample is split into three channels, Untreated (U), Oxidized (O) and Reduced (R). Each channel undergoes the Arsenomolybdenum Blue reaction, a camera reads the blue color of each channel inside a light box, and a GoGo Board runs the sequence and decides whether a result is accepted (VALID), must be re-measured (RETRY) or is unusable (INVALID).

The web app stores and shows results: samples, measurement runs, image indices A*, differences ΔA* between channels, temperature and QC status. It shows trends over time, compares water sources, and calibrates against standards. It never replaces calibration, the board's QC decision or laboratory confirmation.

## Distinct mechanism

Multi-channel differential colorimetry: the differences between the U, O and R channels separate the arsenic signal from phosphate interference and indicate As(V) versus As(III).

- ΔA*_total = A*_O − A*_R
- ΔA*_As(V) = A*_U − A*_R
- ΔA*_As(III) = A*_O − A*_U

## Users and situation

- **Primary (now): judges at the CMU 2026 innovation competition.** The team opens the web app on a laptop next to the light box during the demo. Judges must understand the U/O/R mechanism and read a result within seconds.
- Secondary: the student team (สารหนูอู้หูไก่ย่าง, Princess Chulabhorn Science High School Suphanburi), who record and compare their own experiments.
- Future: environmental offices and local administrations monitoring water sources.

## Usage environment

Used in both lighting conditions: bright labs and presentation rooms, and dimmed rooms next to the light box so screen glare does not interfere with photos. Light and dark modes must both be designed deliberately.

## Constraints

- Runs on a single laptop, offline (only map tiles need internet). Python FastAPI + Jinja templates, no build step.
- Thai UI throughout.
- **Result rules (must not change):** the µg/L figure appears only when QC = VALID, the calibration curve is verified, and the value is inside the calibration range and at or above the LOQ. Otherwise only a level is shown: low / near limit / over limit / inconclusive. WHO limit: 10 µg/L; near limit from 5 µg/L.
- Every result is labeled as preliminary screening and must be confirmed by a standard method (ICP-MS / AAS).
- Demo data is fictional and must always be labeled as such.

## Brand commitments

None. Free to change everything except the content, features and result rules (confirmed by the team, 2026-11-22).

## Platform

web
