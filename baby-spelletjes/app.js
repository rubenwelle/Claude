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

  return { start, noot };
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
