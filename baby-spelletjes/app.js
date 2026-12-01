'use strict';

/* =========================================================
   Geluid: alles wordt door de browser zelf gemaakt (Web Audio),
   dus er zijn geen geluidsbestanden nodig.
   ========================================================= */
const Geluid = (() => {
  let ctx = null;

  // Browsers staan geluid pas toe na een tik; daarom maken we de
  // AudioContext pas aan bij de eerste aanraking.
  function start() {
    if (!ctx) {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return null;
      ctx = new AC();
    }
    if (ctx.state === 'suspended') ctx.resume();
    return ctx;
  }

  // Pentatonische toonladder: alle noten klinken goed samen,
  // hoe wild er ook getikt wordt.
  const TONEN = [0, 2, 4, 7, 9, 12, 14, 16, 19, 21];
  const BASIS = 261.63; // C4

  function noot(index, type = 'sine') {
    const c = start();
    if (!c) return;
    const freq = BASIS * Math.pow(2, TONEN[index % TONEN.length] / 12);
    const nu = c.currentTime;

    const osc = c.createOscillator();
    const osc2 = c.createOscillator();
    const volume = c.createGain();

    osc.type = type;
    osc.frequency.setValueAtTime(freq, nu);
    osc2.type = 'sine';
    osc2.frequency.setValueAtTime(freq * 2, nu); // zachte boventoon

    // Kort, zacht "pling": snel aan, rustig uitsterven
    volume.gain.setValueAtTime(0.0001, nu);
    volume.gain.exponentialRampToValueAtTime(0.25, nu + 0.015);
    volume.gain.exponentialRampToValueAtTime(0.0001, nu + 0.9);

    const boven = c.createGain();
    boven.gain.value = 0.15;
    osc2.connect(boven).connect(volume);
    osc.connect(volume).connect(c.destination);

    osc.start(nu); osc2.start(nu);
    osc.stop(nu + 1); osc2.stop(nu + 1);
  }

  // Knal voor een ballon: een harde "pop" (ruisstoot) met een holle "plop" erachter
  function plop() {
    const c = start();
    if (!c) return;
    const nu = c.currentTime;

    const uit = c.createDynamicsCompressor();
    uit.connect(c.destination);

    // 1. Pop: heel korte, felle ruisstoot
    const lengte = Math.floor(c.sampleRate * 0.06);
    const buffer = c.createBuffer(1, lengte, c.sampleRate);
    const data = buffer.getChannelData(0);
    for (let i = 0; i < lengte; i++) data[i] = (Math.random() * 2 - 1) * Math.pow(1 - i / lengte, 4);
    const ruis = c.createBufferSource();
    ruis.buffer = buffer;
    const hoog = c.createBiquadFilter();
    hoog.type = 'highpass';
    hoog.frequency.value = 900;
    const ruisVol = c.createGain();
    ruisVol.gain.value = 1.4;
    ruis.connect(hoog).connect(ruisVol).connect(uit);
    ruis.start(nu);

    // 2. Plop: snel dalende toon, zoals een kurk
    const osc = c.createOscillator();
    osc.type = 'sine';
    osc.frequency.setValueAtTime(900, nu);
    osc.frequency.exponentialRampToValueAtTime(150, nu + 0.09);
    const g = c.createGain();
    g.gain.setValueAtTime(0.0001, nu);
    g.gain.exponentialRampToValueAtTime(0.9, nu + 0.005);
    g.gain.exponentialRampToValueAtTime(0.0001, nu + 0.14);
    osc.connect(g).connect(uit);
    osc.start(nu); osc.stop(nu + 0.16);
  }

  // Een Nederlandse stem van het apparaat zelf (spraaksynthese)
  let stem = null;
  function kiesStem() {
    if (!window.speechSynthesis) return;
    const stemmen = speechSynthesis.getVoices();
    stem = stemmen.find(v => /^nl[-_]NL/i.test(v.lang)) || stemmen.find(v => /^nl/i.test(v.lang)) || null;
  }
  if (window.speechSynthesis) {
    kiesStem();
    speechSynthesis.addEventListener && speechSynthesis.addEventListener('voiceschanged', kiesStem);
  }

  function spreek(tekst) {
    if (!window.speechSynthesis) return false;
    speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(tekst);
    u.lang = 'nl-NL';
    if (stem) u.voice = stem;
    u.rate = 0.85;
    u.pitch = 1.25;
    speechSynthesis.speak(u);
    return true;
  }

  // Opnames (mp3) één keer laden en daarna direct afspelen via Web Audio
  const opnames = {};
  function laad(url) {
    if (opnames[url]) return opnames[url];
    opnames[url] = fetch(url)
      .then(r => { if (!r.ok) throw new Error(r.status); return r.arrayBuffer(); })
      .then(data => new Promise((ok, fout) => {
        const c = start();
        if (!c) return fout(new Error('geen audio'));
        // Callback-vorm werkt ook op oudere iPhones
        c.decodeAudioData(data, ok, fout);
      }))
      .catch(e => { delete opnames[url]; throw e; });
    return opnames[url];
  }

  // Speelt een opname af; geeft false terug als dat (nog) niet lukt
  function speel(url, alsHetNietLukt) {
    laad(url).then(buffer => {
      const c = start();
      const bron = c.createBufferSource();
      bron.buffer = buffer;
      bron.connect(c.destination);
      bron.start();
    }).catch(() => alsHetNietLukt && alsHetNietLukt());
  }

  return { start, noot, plop, spreek, laad, speel };
})();

/* =========================================================
   Navigatie tussen startscherm en spelletjes
   ========================================================= */
const spellen = {};
let huidigSpel = null;

function toonScherm(id) {
  document.querySelectorAll('.scherm').forEach(s => s.classList.toggle('actief', s.id === id));
  document.body.classList.toggle('in-spel', id !== 'menu');
}

function startSpel(naam) {
  Geluid.start();
  probeerSchermvullend();
  huidigSpel = spellen[naam];
  toonScherm(naam);
  huidigSpel && huidigSpel.start && huidigSpel.start();
}

function naarMenu() {
  huidigSpel && huidigSpel.stop && huidigSpel.stop();
  window.speechSynthesis && speechSynthesis.cancel();
  document.activeElement && document.activeElement.blur && document.activeElement.blur();
  huidigSpel = null;
  toonScherm('menu');
}

function probeerSchermvullend() {
  const el = document.documentElement;
  const req = el.requestFullscreen || el.webkitRequestFullscreen;
  if (req && !document.fullscreenElement) {
    try { const p = req.call(el); p && p.catch && p.catch(() => {}); } catch (e) { /* niet ondersteund */ }
  }
}

document.querySelectorAll('.spelknop').forEach(knop => {
  knop.addEventListener('click', () => startSpel(knop.dataset.spel));
});

/* Terugknop: 1,5 seconde vasthouden. Een kind tikt meestal kort,
   dus zo komt het niet per ongeluk terug in het menu. */
(() => {
  const knop = document.getElementById('terug');
  const DUUR = 1500;
  let timer = null;

  function begin(e) {
    e.preventDefault();
    e.stopPropagation();
    knop.classList.add('vasthouden');
    timer = setTimeout(() => { stoppen(); naarMenu(); }, DUUR);
  }
  function stoppen() {
    clearTimeout(timer);
    timer = null;
    knop.classList.remove('vasthouden');
  }
  knop.addEventListener('pointerdown', begin);
  ['pointerup', 'pointerleave', 'pointercancel'].forEach(t => knop.addEventListener(t, stoppen));
})();

/* Kindveilig: geen zoomen, geen lang-indrukken-menu, geen terugswipe-scroll */
document.addEventListener('contextmenu', e => e.preventDefault());
document.addEventListener('gesturestart', e => e.preventDefault());
document.addEventListener('dblclick', e => e.preventDefault());

/* =========================================================
   Spel: Tikken
   Waar je ook tikt, verschijnt een vrolijke vorm met een geluidje.
   Links klinkt laag, rechts klinkt hoog.
   ========================================================= */
spellen.tikken = (() => {
  const veld = document.getElementById('tikken');
  const KLEUREN = ['#ff595e', '#ffca3a', '#8ac926', '#1982c4', '#6a4c93', '#ff7aa2', '#00c2a8', '#ff924c'];
  const MAX_VORMEN = 40;

  const VORMEN = {
    cirkel: k => `<circle cx="50" cy="50" r="46" fill="${k}"/>`,
    ster: k => `<polygon points="50,4 61,37 96,37 68,58 78,92 50,72 22,92 32,58 4,37 39,37" fill="${k}" stroke="${k}" stroke-width="6" stroke-linejoin="round"/>`,
    hart: k => `<path d="M50 90 C20 68 4 50 4 30 C4 14 16 4 29 4 C39 4 46 10 50 18 C54 10 61 4 71 4 C84 4 96 14 96 30 C96 50 80 68 50 90 Z" fill="${k}"/>`,
    vierkant: k => `<rect x="8" y="8" width="84" height="84" rx="18" fill="${k}"/>`,
    driehoek: k => `<polygon points="50,8 94,88 6,88" fill="${k}" stroke="${k}" stroke-width="8" stroke-linejoin="round"/>`,
  };
  const VORM_NAMEN = Object.keys(VORMEN);
  const GEZICHT = `<circle cx="38" cy="46" r="5" fill="#2b2d42"/><circle cx="62" cy="46" r="5" fill="#2b2d42"/><path d="M36 60 Q50 72 64 60" stroke="#2b2d42" stroke-width="5" fill="none" stroke-linecap="round"/>`;

  const willekeurig = lijst => lijst[Math.floor(Math.random() * lijst.length)];

  function tik(e) {
    e.preventDefault();
    const rect = veld.getBoundingClientRect();
    const x = e.clientX - rect.left;
    const y = e.clientY - rect.top;

    const kleur = willekeurig(KLEUREN);
    const vormNaam = willekeurig(VORM_NAMEN);
    const maat = Math.round(Math.min(rect.width, rect.height) * (0.18 + Math.random() * 0.12));

    // Vorm met (soms) een lachend gezichtje
    const vorm = document.createElement('div');
    vorm.className = 'vorm';
    vorm.style.left = x + 'px';
    vorm.style.top = y + 'px';
    vorm.style.setProperty('--maat', maat + 'px');
    vorm.style.setProperty('--draai-start', (Math.random() * 120 - 60) + 'deg');
    vorm.style.setProperty('--draai-eind', (Math.random() * 60 - 30) + 'deg');
    vorm.innerHTML = `<svg viewBox="0 0 100 100">${VORMEN[vormNaam](kleur)}${Math.random() < 0.5 ? GEZICHT : ''}</svg>`;
    vorm.addEventListener('animationend', () => vorm.remove());

    const golf = document.createElement('div');
    golf.className = 'ring-golf';
    golf.style.left = x + 'px';
    golf.style.top = y + 'px';
    golf.style.setProperty('--kleur', kleur);
    golf.addEventListener('animationend', () => golf.remove());

    veld.append(golf, vorm);

    // Niet te veel tegelijk op het scherm (houdt oudere telefoons snel)
    const alle = veld.querySelectorAll('.vorm');
    if (alle.length > MAX_VORMEN) alle[0].remove();

    // Toonhoogte hangt af van waar je tikt: links laag, rechts hoog
    const toon = Math.min(9, Math.floor((x / rect.width) * 10));
    Geluid.noot(toon, vormNaam === 'ster' ? 'triangle' : 'sine');

    // Achtergrond verkleurt langzaam mee
    veld.style.setProperty('--tint', Math.floor(Math.random() * 360));

    if (navigator.vibrate) navigator.vibrate(15);
  }

  veld.addEventListener('pointerdown', tik);

  return {
    start() {},
    stop() { veld.innerHTML = ''; },
  };
})();

const KLEUREN_FEEST = ['#ff595e', '#ffca3a', '#8ac926', '#1982c4', '#6a4c93', '#ff7aa2', '#00c2a8', '#ff924c'];
const kies = lijst => lijst[Math.floor(Math.random() * lijst.length)];

/* =========================================================
   Spel: Typen
   Elke toets laat een grote letter zien, met een plaatje en
   een stem die de letter en het woord zegt. Werkt met het
   schermtoetsenbord van de telefoon en met een echt toetsenbord.
   ========================================================= */
spellen.typen = (() => {
  const veld = document.getElementById('typen');
  const letterEl = document.getElementById('typ-letter');
  const woordEl = document.getElementById('typ-woord');
  const spoorEl = document.getElementById('typ-spoor');
  const invoer = document.getElementById('typ-invoer');

  // Zo spreek je de letters uit in het Nederlandse alfabet
  const LETTERNAMEN = {
    A: 'aa', B: 'bee', C: 'cee', D: 'dee', E: 'ee', F: 'ef', G: 'gé',
    H: 'haa', I: 'ie', J: 'jee', K: 'kaa', L: 'el', M: 'em', N: 'en',
    O: 'oo', P: 'pee', Q: 'kuu', R: 'er', S: 'es', T: 'tee', U: 'uu',
    V: 'vee', W: 'wee', X: 'iks', Y: 'ij', Z: 'zet',
  };
  const ALFABET = Object.keys(LETTERNAMEN);
  const CIJFERS = ['nul', 'een', 'twee', 'drie', 'vier', 'vijf', 'zes', 'zeven', 'acht', 'negen'];
  let toonIndex = 0;

  function toon(teken) {
    if (!teken || !teken.trim()) return;
    const letter = teken.toLocaleUpperCase('nl');
    const kleur = kies(KLEUREN_FEEST);

    letterEl.textContent = letter;
    letterEl.style.setProperty('--letterkleur', kleur);
    letterEl.classList.remove('hop');
    void letterEl.offsetWidth; // animatie opnieuw starten
    letterEl.classList.add('hop');

    if (LETTERNAMEN[letter]) {
      woordEl.textContent = '';
      Geluid.spreek(LETTERNAMEN[letter]) || Geluid.noot(toonIndex++);
    } else if (/[0-9]/.test(letter)) {
      woordEl.textContent = '⭐'.repeat(Math.max(1, Number(letter)));
      Geluid.spreek(CIJFERS[Number(letter)]) || Geluid.noot(toonIndex++);
    } else {
      woordEl.textContent = '';
      if (/\p{L}/u.test(letter)) Geluid.spreek(letter.toLowerCase());
      else Geluid.noot(toonIndex++);
    }

    const span = document.createElement('span');
    span.textContent = letter;
    span.style.color = kleur;
    spoorEl.appendChild(span);
    while (spoorEl.children.length > 30) spoorEl.firstChild.remove();
  }

  // Schermtoetsenbord: het verborgen invoerveld vangt alle tekens op
  invoer.addEventListener('input', () => {
    const tekens = Array.from(invoer.value);
    invoer.value = '';
    if (tekens.length) toon(tekens[tekens.length - 1]);
  });

  // Echt toetsenbord als het invoerveld geen focus heeft
  document.addEventListener('keydown', e => {
    if (huidigSpel !== spellen.typen || document.activeElement === invoer) return;
    if (e.key.length === 1 && !e.ctrlKey && !e.metaKey) { e.preventDefault(); toon(e.key); }
  });

  // Tikken op het scherm opent het toetsenbord en laat ook al een letter zien
  veld.addEventListener('click', e => {
    if (e.target.closest('#terug')) return;
    invoer.focus();
    if (!veld.classList.contains('toetsenbord-open')) toon(kies(ALFABET));
  });

  // Ruimte boven het toetsenbord bijhouden, zodat de letter zichtbaar blijft
  function pasAan() {
    const vv = window.visualViewport;
    const hoogte = vv ? vv.height : window.innerHeight;
    veld.style.setProperty('--zichtbaar', hoogte + 'px');
    veld.classList.toggle('toetsenbord-open', hoogte < window.innerHeight * 0.8);
    if (vv && vv.offsetTop) window.scrollTo(0, 0);
  }
  if (window.visualViewport) {
    visualViewport.addEventListener('resize', pasAan);
    visualViewport.addEventListener('scroll', pasAan);
  }

  return {
    start() {
      spoorEl.textContent = '';
      woordEl.textContent = '';
      letterEl.textContent = 'A';
      pasAan();
      // Op een computer meteen klaar om te typen; op een telefoon pas na een tik
      if (!matchMedia('(pointer: coarse)').matches) invoer.focus();
    },
    stop() { invoer.blur(); },
  };
})();

/* =========================================================
   Spel: Dieren
   Tik op een dier: het wiebelt en een stem zegt wat het dier zegt.
   ========================================================= */
spellen.dieren = (() => {
  const raster = document.getElementById('dieren-raster');
  const tekstEl = document.getElementById('dier-tekst');
  const DIEREN = [
    { emoji: '🐮', naam: 'koe', geluid: 'boe', lidwoord: 'de' },
    { emoji: '🐷', naam: 'varken', geluid: 'knor knor', lidwoord: 'het' },
    { emoji: '🐶', naam: 'hond', geluid: 'woef woef', lidwoord: 'de' },
    { emoji: '🐱', naam: 'poes', geluid: 'miauw', lidwoord: 'de' },
    { emoji: '🐑', naam: 'schaap', geluid: 'bèèè', lidwoord: 'het' },
    { emoji: '🦆', naam: 'eend', geluid: 'kwak kwak', lidwoord: 'de' },
  ];

  raster.innerHTML = DIEREN.map((d, i) =>
    `<button class="dier" data-i="${i}" aria-label="${d.naam}">${d.emoji}</button>`).join('');

  raster.addEventListener('pointerdown', e => {
    const knop = e.target.closest('.dier');
    if (!knop) return;
    e.preventDefault();
    const d = DIEREN[Number(knop.dataset.i)];
    knop.classList.remove('wiebel');
    void knop.offsetWidth;
    knop.classList.add('wiebel');
    tekstEl.textContent = `${d.geluid}!`;
    // Echte opname van het dier; lukt dat niet, dan zegt de stem het geluid
    Geluid.speel(`geluiden/${d.naam}.mp3`, () => Geluid.spreek(`${d.geluid}!`) || Geluid.noot(Number(knop.dataset.i) * 2));
    if (navigator.vibrate) navigator.vibrate(20);
  });

  return {
    start() {
      tekstEl.textContent = 'Tik op een dier';
      // Alvast laden, zodat het geluid meteen klinkt bij de eerste tik
      DIEREN.forEach(d => Geluid.laad(`geluiden/${d.naam}.mp3`).catch(() => {}));
    },
    stop() {},
  };
})();

/* =========================================================
   Spel: Ballonnen
   Ballonnen zweven omhoog. Tik erop en ze knappen met confetti.
   ========================================================= */
spellen.ballonnen = (() => {
  const veld = document.getElementById('ballonnen');
  const MAX = 7;
  let ballonnen = [];
  let frame = null;
  let laatste = 0;
  let volgendeOver = 0;

  function ballonSvg(kleur) {
    return `<svg viewBox="0 0 100 160">
      <path d="M50 108 Q44 130 54 145 Q60 155 50 160" stroke="#fff" stroke-width="2.5" fill="none" opacity=".8"/>
      <ellipse cx="50" cy="52" rx="44" ry="52" fill="${kleur}"/>
      <ellipse cx="34" cy="32" rx="10" ry="16" fill="#fff" opacity=".35" transform="rotate(-20 34 32)"/>
      <polygon points="44,104 56,104 50,112" fill="${kleur}"/>
    </svg>`;
  }

  function nieuweBallon() {
    const rect = veld.getBoundingClientRect();
    const maat = Math.round(Math.min(rect.width, rect.height) * (0.22 + Math.random() * 0.08));
    const kleur = kies(KLEUREN_FEEST);
    const el = document.createElement('div');
    el.className = 'ballon';
    el.style.setProperty('--b', maat + 'px');
    el.innerHTML = ballonSvg(kleur);
    const b = {
      el, kleur, maat,
      x: Math.random() * (rect.width - maat),
      y: rect.height + 10,
      snelheid: rect.height / (7 + Math.random() * 4), // pixels per seconde
      fase: Math.random() * Math.PI * 2,
    };
    el.addEventListener('pointerdown', e => { e.preventDefault(); e.stopPropagation(); knal(b, e); });
    veld.appendChild(el);
    ballonnen.push(b);
  }

  function knal(b, e) {
    if (!b.el.isConnected) return;
    const rect = veld.getBoundingClientRect();
    const cx = e.clientX - rect.left;
    const cy = e.clientY - rect.top;
    for (let i = 0; i < 14; i++) {
      const s = document.createElement('div');
      s.className = 'snipper';
      const hoek = (i / 14) * Math.PI * 2;
      const afstand = 60 + Math.random() * 70;
      s.style.left = cx + 'px';
      s.style.top = cy + 'px';
      s.style.background = i % 2 ? b.kleur : kies(KLEUREN_FEEST);
      s.style.setProperty('--dx', Math.cos(hoek) * afstand + 'px');
      s.style.setProperty('--dy', Math.sin(hoek) * afstand + 'px');
      s.addEventListener('animationend', () => s.remove());
      veld.appendChild(s);
    }
    b.el.remove();
    ballonnen = ballonnen.filter(x => x !== b);
    Geluid.plop();
    if (navigator.vibrate) navigator.vibrate(30);
  }

  function stap(tijd) {
    const dt = laatste ? Math.min(0.05, (tijd - laatste) / 1000) : 0;
    laatste = tijd;
    // Hoe minder ballonnen, hoe sneller ze opstijgen (tot ruim 3x zo snel)
    const tempo = 1 + (MAX - ballonnen.length) * 0.4;
    volgendeOver -= dt * tempo;
    if (volgendeOver <= 0 && ballonnen.length < MAX) {
      nieuweBallon();
      volgendeOver = 0.8 + Math.random() * 0.9;
    }
    for (const b of ballonnen) {
      b.y -= b.snelheid * tempo * dt;
      b.fase += dt * 1.5;
      const zwaai = Math.sin(b.fase) * 14;
      b.el.style.transform = `translate(${b.x + zwaai}px, ${b.y}px) rotate(${zwaai / 3}deg)`;
      if (b.y < -b.maat * 1.7) b.el.remove();
    }
    ballonnen = ballonnen.filter(b => b.el.isConnected);
    frame = requestAnimationFrame(stap);
  }

  // Tikken naast een ballon geeft ook een klein geluidje
  veld.addEventListener('pointerdown', e => {
    if (e.target === veld) Geluid.noot(Math.floor(Math.random() * 5));
  });

  return {
    start() {
      laatste = 0;
      volgendeOver = 0;
      frame = requestAnimationFrame(stap);
      // Begin met een paar ballonnen die al onderweg zijn
      setTimeout(() => {
        const rect = veld.getBoundingClientRect();
        for (let i = 0; i < 3; i++) { nieuweBallon(); ballonnen[ballonnen.length - 1].y = rect.height * (0.3 + i * 0.22); }
      }, 0);
    },
    stop() {
      cancelAnimationFrame(frame);
      ballonnen = [];
      veld.innerHTML = '';
    },
  };
})();
