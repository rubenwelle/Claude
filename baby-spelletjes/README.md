# Baby Speeltuin

Een website met hele simpele spelletjes voor kinderen van 1 tot 3 jaar,
gemaakt voor telefoons en tablets. Geen reclame, geen links naar buiten,
alles draait in de browser. De stem is de
Nederlandse voorleesstem van het apparaat zelf.

## Spelletjes

| Spel   | Wat gebeurt er                                                          |
|--------|-------------------------------------------------------------------------|
| Tikken | Waar je tikt verschijnt een vrolijke vorm met een geluidje. Links klinkt laag, rechts hoog. Meerdere vingers tegelijk mag ook. |
| Typen  | Elke toets laat een grote letter zien en een stem zegt de letter zoals in het Nederlandse alfabet ("kaa"). Cijfers tonen zoveel sterren. Tik op het scherm om het toetsenbord te openen; een echt toetsenbord werkt ook. |
| Dieren | Tik op een dier: het wiebelt en je hoort een echte opname van dat dier. Zie `geluiden/BRONNEN.md` voor de makers. |
| Ballonnen | Ballonnen zweven omhoog; hoe minder er op het scherm zijn, hoe sneller ze komen. Tik erop en ze knappen met confetti en een plop. |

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

Start de meegeleverde server in deze map:

```
python3 server.py
```

Hij laat het adres voor je telefoon zien (zelfde wifi), bijvoorbeeld
`http://192.168.2.32:8080`. De server zegt tegen de telefoon dat hij niets
mag onthouden, zodat je na een `git pull` altijd de nieuwste versie ziet.

## Bestanden

| Bestand      | Wat het doet                                   |
|--------------|------------------------------------------------|
| `index.html` | Startscherm, speelvelden en de terugknop       |
| `style.css`  | Opmaak en animaties                            |
| `app.js`     | Geluid (Web Audio), navigatie en de spelletjes |
| `server.py`  | Lokale webserver zonder cache                  |
