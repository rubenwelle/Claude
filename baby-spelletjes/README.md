# Baby Speeltuin

Een website met hele simpele spelletjes voor kinderen van 1 tot 3 jaar,
gemaakt voor telefoons en tablets. Geen reclame, geen links naar buiten,
geen geluidsbestanden: alles draait in de browser.

## Spelletjes

| Spel   | Wat gebeurt er                                                          |
|--------|-------------------------------------------------------------------------|
| Tikken | Waar je tikt verschijnt een vrolijke vorm met een geluidje. Links klinkt laag, rechts hoog. Meerdere vingers tegelijk mag ook. |

## Kindveilig

- **Terug naar het menu** gaat alleen door het huisje linksboven 1,5 seconde
  ingedrukt te houden. Kort tikken doet niets.
- Zoomen, scrollen en het lang-indrukken-menu zijn uitgezet.
- **Schermvullend:** open de site in Safari, tik op Deel > "Zet op beginscherm".
  Via het icoon "Speeltuin" opent hij zonder adresbalk, over het hele scherm.
  (Op Android: menu > "Toevoegen aan startscherm".)
- Zet de telefoon vast in de app, zodat je kind er niet uit kan:
  - **iPhone/iPad:** Instellingen > Toegankelijkheid > Begeleide toegang.
    Daarna 3x op de zijknop drukken in de browser.
  - **Android:** Instellingen > Beveiliging > Scherm vastzetten
    (heet soms "App vastzetten").

## Lokaal testen

Open `index.html` direct in een browser, of start een kleine webserver
in deze map:

```
python3 -m http.server 8000
```

en ga op je telefoon (zelfde wifi) naar `http://<ip-van-je-pc>:8000`.

## Bestanden

| Bestand      | Wat het doet                                   |
|--------------|------------------------------------------------|
| `index.html` | Startscherm, speelvelden en de terugknop       |
| `style.css`  | Opmaak en animaties                            |
| `app.js`     | Geluid (Web Audio), navigatie en de spelletjes |
