Created: 2026-12-07 19:18
#coffee/recipe #note

This baseline **La Marzocco Linea Mini R + Varia VS6 Espresso Guide** serves as the primary dial-in reference for 58mm commercial espresso extraction using tank-mode **pre-brewing** (solenoid pulse without pump), the **17g basket + IMS Big Bang puck screen**, and variable-RPM grinding.

---

## Equipment & Baseline Parameters

- **Machine:** La Marzocco Linea Mini R (58mm portafilter, rotary pump at default **9 bar**, tank-mode **pre-brewing ON** — e.g., 2s on / 3–4s pause)
- **Basket & Puck Prep:** Stock **17g** precision basket + **IMS Big Bang puck screen** + WDT + 58.5mm tamper
- **Grinder:** **Varia VS6** (stepless dial, variable speed 500–1600 RPM)

### Basket Fill & Headspace Rule (17g Basket + Big Bang Puck Screen)

Dose by **volume** rather than strictly by weight, since bean density varies substantially across roast levels:

- **Dense Light / Medium-Light beans:** **17.5 – 18.5g** *(less volume per gram; 17g can leave excess headspace and wet pucks)*
- **Medium beans:** **17.0 – 17.5g**
- **Medium-Dark / Dark beans:** **16.0 – 16.5g**
- **Dry Fit Test:** Tamp, place the **Big Bang puck screen** on top, lock the portafilter in **dry**, and immediately remove it.
  - **Ideal:** No dent, or at most a barely visible kiss from the dispersion screw (~1–2 mm clearance for puck expansion).
  - **Too full:** Hard to lock in or screw presses into the puck screen $\rightarrow$ reduce dose by **0.5g**.
  - **Too empty:** Soupy/wet puck and occasional edge channeling $\rightarrow$ increase dose by **0.5g**.

---

## Starting Presets (by Roast & Process)

| Coffee Type | Dose (17g + screen) | Target Ratio (Yield) | Temp (PID) | VS6 Grind | VS6 RPM | Target Time *(incl. pre-brew)* |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Light Washed** *(floral, tea-like, citrus)* | 17.5–18.0g | **1:2.5 – 1:3.0** *(44–54g)* | **93–94°C** | 1.3–1.6 | 800–1000 | 24–30s |
| **Light–Med Natural / Anaerobic** *(fruity, funky)* | 17.5–18.0g | **1:2.3 – 1:2.7** *(40–48g)* | **91–93°C** | 1.3–1.6 | 800–1000 | 24–28s |
| **Medium Specialty** *(balanced, chocolate/fruit)* | 17.0–17.5g | **1:2.0 – 1:2.2** *(34–38g)* | **92–93°C** | 1.3–1.5 | 1000–1200 | 26–30s |
| **Medium-Dark / Classic Italian** *(nutty, cocoa)* | 16.5–17.0g | **1:1.7 – 1:2.0** *(28–34g)* | **90–91°C** | 1.5–1.8 | 1000–1200 | 25–28s |

*(Process rule of thumb: **Naturals and Anaerobics** are more porous and soluble than **Washed** coffees of the same roast color — start 1–2°C cooler and slightly coarser to avoid roasty bitterness.)*

---

## Order of Adjustments

Modify **one variable at a time**, following this hierarchy:

1. **Dose (Lock First):** Establish once per bag via the dry puck-screen fit test above, then keep constant during dial-in.
2. **Grind Size (Flow & Extraction Time):**
   - **Finer (`-0.1` to `-0.2`):** Slower flow, higher extraction, heavier body. Avoid over-tightening (>33–35s on light roasts), which causes micro-channeling and hollow sourness.
   - **Coarser (`+0.1` to `+0.2`):** Faster flow, cleaner bed, reduced channeling.
3. **Yield / Ratio (Primary Balance Lever):**
   - **Sour / sharp / salty** $\rightarrow$ Pull **longer** (+4–6g yield).
   - **Bitter / dry / roasty finish** $\rightarrow$ Pull **shorter** (-4–6g yield).
4. **Temperature (Brightness vs. Roastiness):**
   - **Raise (`+1–2°C`, up to 94–95°C):** Increases extraction and sweetness on dense light washed coffees.
   - **Lower (`-1–2°C`, down to 90–92°C):** Cuts burnt/roasty bitterness and astringency, especially on Naturals and medium/dark roasts.
5. **Varia VS6 RPM (Clarity vs. Body):**
   - **Lower (`600–900 RPM`):** Produces fewer fines $\rightarrow$ higher **flavor clarity**, cleaner acidity, slightly faster flow.
   - **Higher (`1100–1400 RPM`):** Produces more fines $\rightarrow$ heavier **syrupy body**, richer crema, slightly slower flow.
6. **Pressure (`9 bar` Default):**
   - Keep at the factory **9 bar** setting; tank-mode pre-brewing, the puck screen, and variable RPM provide full control without OPV modification.

---

## Quick Taste Troubleshooting

| Taste & Flow Symptom | Likely Cause | Primary Fix |
| :--- | :--- | :--- |
| **Sour + fast (<20s) + spraying** | Too coarse / channeling | Grind **finer** (`-0.2` to `-0.3`) and verify WDT/headspace. |
| **Sour + slow (>33s) + flat** | Too fine (fines choking / micro-channeling) | Grind **coarser** (`+0.2`) and pull a slightly longer yield. |
| **Bitter / "burnt" / dry finish** | Tail-end or thermal over-extraction | Drop **temperature (`-2°C`)** and/or stop **shorter** (`-5g`). |
| **Balanced but muted / low clarity** | Excess fines or overly tight flow | Lower **VS6 RPM (`700–800`)** + slightly coarser/faster 1:2.5 shot (~22–25s). |

---

## See Also
- [[Coffee Dashboard]]
- [[Coffee/Recipes/Sage Espresso Base|Sage Espresso Base]]
- [[Coffee/Theory/Espresso Extraction & Dialing In|Espresso Extraction & Dialing In]]
- [[Coffee/Theory/Barista Toolkit & Puck Preparation|Barista Toolkit & Puck Preparation]]
- [[Coffee/Theory/Flavours & Sensory|Flavours & Sensory]]

#### Tags
#coffee #coffee_recipe #espresso #linea_mini #varia_vs6 #dialing_in #brewing
