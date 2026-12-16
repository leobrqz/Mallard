(() => {
	'use strict';
	const hero = document.querySelector('.hero');
	const canvas = hero.querySelector('canvas');
	const ctx = canvas.getContext('2d');
	const duck = hero.querySelector('.swimmer');
	const motion = hero.querySelector('.motion');
	const sound = hero.querySelector('.sound');
	const world = hero.querySelector('.world');
	const explore = hero.querySelector('.explore');
	const dial = hero.querySelector('.lake-time');
	const slider = dial.querySelector('input');
	const live = dial.querySelector('button');
	const hint = hero.querySelector('.lake-hint');
	let press;
	const portrait = matchMedia('(max-aspect-ratio: 9/10)');
	const reduced = matchMedia('(prefers-reduced-motion: reduce)');
	let visible = true;
	let paused = false;
	let frame;
	let time = 0;
	let last = 0;
	let scene;
	let exploring = false;
	let preview = null;
	let shownMinute = -1;
	function localMinutes() {
		const now = new Date();
		return now.getHours()*60 + now.getMinutes() + now.getSeconds()/60 + now.getMilliseconds()/60000;
	}
	function syncDial(minutes) {
		const m = Math.floor(minutes);
		if (shownMinute === m) return;
		shownMinute = m;
		const stamp = [Math.floor(m/60), m%60].map(v => String(v).padStart(2,'0')).join(':');
		slider.value = m;
		slider.setAttribute('aria-valuetext', stamp);
		dial.querySelector('span').textContent = stamp;
		dial.querySelector('use').setAttribute('href', m>=360 && m<1080 ? '#sun' : '#moon');
	}
	let quality = 1;
	let slowFrames = 0;
	let drag;
	const target = {x: 0, y: 0, zoom: 1};
	const view = {...target};

	// Coordinates follow the two versions of the artwork, including their waterlines.
	const motes = Array.from({ length: 110 }, () => ({
		x: Math.random(), y: Math.random(), offset: Math.random() * 45, speed: .5 + Math.random()
	}));
	function draw(t) {
		const { width: w, height: h } = canvas;
		const tall = portrait.matches;
		ctx.clearRect(0, 0, w, h);
		const dot = (x, y, width, height, color, opacity) => {
			ctx.globalAlpha = opacity;
			ctx.fillStyle = color;
			ctx.fillRect(Math.round(x), Math.round(y), width, height);
		};
		// Keep the falls and the cabin lights anchored to the background pixels.
		const falls = tall
			? [[.119, .76, .793], [.155, .797, .845]]
			: [[.109, .58, .653], [.132, .664, .777]];
		for (const [x, top, bottom] of falls) {
			for (let j = 0; j < 9; j++) {
				const drop = (t * (1.1 + j * .08) + j * .37) % 1;
				const width = tall ? .008 : .002;
				dot((x + width * (j % 7 - 3)) * w, (top + drop * (bottom - top)) * h,
					1 + j % 2, 4 + j, '#b3edff', Math.sin(drop * Math.PI) * .42);
			}
		}
		const chimneyX = (tall ? .847 : .868) * w;
		const chimneyY = (tall ? .704 : .428) * h;
		for (let j = 0; j < 9; j++) {
			const rise = (t / 6 + j / 9) % 1;
			const size = Math.round(Math.min(w, h) * (.008 + rise * .02));
			const drift = (rise * .044 + Math.sin(t + j) * .004) * w;
			dot(chimneyX + drift, chimneyY - rise * h * .092 - size, size, size,
				'#e6d9ed', (1 - rise) * .26);
		}
		const lampX = (tall ? .574 : .67) * w;
		const lampY = (tall ? .83 : .702) * h;
		const glow = ctx.createRadialGradient(lampX, lampY, 0, lampX, lampY, Math.min(w, h) * .05);
		glow.addColorStop(0, '#ffbb51');
		glow.addColorStop(1, '#ff712900');
		dot(lampX - 100, lampY - 100, 200, 200, glow, .25 + Math.sin(t * 3) * .13);
		for (let i = 0; i < motes.length; i++) {
			const { x, y, offset, speed } = motes[i];
			const a = t * speed + offset;
			const pulse = (1 + Math.sin(a * 1.8)) / 2;
			if (i < 34) {
				// Stars
				const sx = x * w;
				const sy = y * h * (tall ? .6 : .43);
				if (x > .2 && x < .8 && y > .4) continue;
				dot(sx, sy, 2, 2, '#f2edff', pulse * .88);
				if (i % 4 === 0) {
					dot(sx - 2, sy, 6, 2, '#edecff', pulse ** 6 * .5);
					dot(sx, sy - 2, 2, 6, '#edecff', pulse ** 6 * .5);
				}
			} else if (i < 73) {
				// Short, intermittent reflections on the water
				const sy = (tall ? .865 + y * .105 : .79 + y * .16) * h;
				const sx = (.1 + x * .78) * w + Math.sin(a) * 9;
				dot(sx, sy, Math.round(6 + speed * 9), 2, x > .64 ? '#ffc179' : '#accdff', pulse ** 4 * .68);
			} else if (i < 96) {
				// Fireflies around the banks
				const fx = (i % 2 ? x * .24 : 1 - x * .28) * w + Math.sin(a * .48) * 25;
				const fy = (tall ? .695 + y * .23 : .6 + y * .33) * h + Math.cos(a * .74) * 14;
				dot(fx - 3, fy - 3, 9, 9, '#ffba25', pulse * .13);
				dot(fx, fy, 3, 3, '#ffe574', pulse * .94);
			} else {
				// A little spray at the foot of the falls
				const k = (t * speed * 1.7 + offset) % 1;
				const sx = (tall ? .16 : .138) * w + (x - .5) * k * w * .07;
				const sy = (tall ? .849 : .784) * h - k * (1 - k) * h * y * .095;
				dot(sx, sy, 2, 2, '#ebfdff', 1 - k);
			}
		}

		const phase = t % 16 - 4;
		if (phase > 0 && phase < 1.4) {
			for (let j = 0; j < 24; j++) {
				const k = phase - j * .012;
				if (k < 0) continue;
				const x = w * (.79 - k * .22);
				const y = h * (.018 + k * .12);
				dot(x, y, 4, 2, '#fffada', (1 - j / 24) * Math.max(0, 1 - k));
			}
		}
	}

	function paint(instant = false) {
		if (!scene) {
			if (!hero.classList.contains('fallback')) return;
			if (reduced.matches) ctx.clearRect(0, 0, canvas.width, canvas.height);
			else draw(time);
			return;
		}
		for (const key of Object.keys(view)) {
			view[key] += (target[key] - view[key]) * (instant ? 1 : .075);
		}
		const minutes = preview ?? localMinutes();
		if (exploring) syncDial(minutes);
		scene.draw(time, view.x, view.y, view.zoom, minutes);
	}
	function resize() {
		if (!scene) {
			canvas.width = canvas.clientWidth;
			canvas.height = canvas.clientHeight;
		}
		scene?.resize(quality);
		paint();
	}
	function tick(now) {
		if (now - last >= (scene ? 1000 / 60 - 1 : 1000 / 30 - 1)) {
			const elapsed = now - last;
			time += Math.min(elapsed, 100) / 1000;
			last = now;
			if (scene && quality > .55) {
				slowFrames = Math.max(0, slowFrames + (elapsed > 90 ? 3 : elapsed > 42 ? 1 : -1));
				if (slowFrames > 15) {
					quality *= elapsed > 90 ? .7 : .8;
					scene.resize(quality);
					slowFrames = 0;
				}
			}
			paint();
		}
		frame = requestAnimationFrame(tick);
	}
	function update() {
		cancelAnimationFrame(frame);
		motion.hidden = reduced.matches;
		const label = paused ? 'Resume animations' : 'Pause animations';
		motion.title = label;
		motion.setAttribute('aria-label', label);
		motion.querySelector('use').setAttribute('href', paused ? '#play' : '#pause');
		document.body.classList.toggle('paused', paused);
		if (reduced.matches || paused) paint(true);
		last = performance.now();
		if (visible && !document.hidden && !paused && !reduced.matches) frame = requestAnimationFrame(tick);
	}

	duck.addEventListener('click', () => {
		const still = paused || reduced.matches;
		const heart = duck.querySelector('i');
		heart.getAnimations().forEach(animation => animation.cancel());
		heart.animate([
			{ opacity: 1, transform: 'translateY(0)' },
			{ opacity: 1, offset: .7 },
			{ opacity: 0, transform: still ? 'none' : 'translateY(-2.4rem)' }
		], 1150);
		if (scene && !still) scene.leap();
		if (!scene && !still) duck.querySelector('img').animate([
			{ transform: 'translateY(0)' }, { transform: 'translateY(-12px) rotate(-6deg)' },
			{ transform: 'translateY(0)' }
		], { duration: 420, easing: 'ease-out' });
	});
	function label(button, text, icon) {
		button.title = text;
		button.setAttribute('aria-label', text);
		button.querySelector('use').setAttribute('href', '#' + icon);
	}
	function setExploring(value) {
		exploring = value;
		drag = null;
		document.body.classList.toggle('exploring', value);
		label(explore, value ? 'Return to Mallard' : 'Explore the lake', value ? 'close' : 'expand');
		hint.hidden = dial.hidden = !value;
		for (const element of document.querySelectorAll('.masthead, .hero-copy, .version, .scroll, .section, footer, .skip')) {
			element.inert = value;
		}
		if (value) window.scrollTo({top: 0, behavior: 'instant'});
		Object.assign(target, {x: 0, y: 0, zoom: value ? 1.055 : 1});
		if (!value) {
			preview = null;
			live.setAttribute('aria-pressed','true');
		}
		resize();
		if (paused || reduced.matches) paint(true);
	}
	explore.addEventListener('click', () => setExploring(!exploring));
	slider.addEventListener('input', () => {
		preview = slider.valueAsNumber;
		live.setAttribute('aria-pressed','false');
		paint();
	});
	live.addEventListener('click', () => {
		preview = null;
		live.setAttribute('aria-pressed','true');
		paint();
	});
	// Reduced motion has no animation loop. Refresh only the local clock.
	setInterval(() => {
		if (scene && reduced.matches && visible && !document.hidden && !paused && preview === null) paint(true);
	}, 15000);
	function pan(x, y) {
		target.x = Math.max(-4.8, Math.min(4.8, x));
		target.y = Math.max(-1.35, Math.min(1.7, y));
		if (paused || reduced.matches) paint(true);
	}
	hero.addEventListener('pointerdown', event => {
		press = null;
		if (!scene || event.button !== 0 || event.target.closest('button,a,.scene-controls,.lake-time,h1,p')) return;
		press = {x:event.clientX, y:event.clientY, id:event.pointerId};
		if (!exploring) return;
		drag = {x: target.x, y: target.y, left: event.clientX, top: event.clientY};
		hero.setPointerCapture(event.pointerId);
	});
	hero.addEventListener('pointercancel', () => { press = null; });
	hero.addEventListener('pointerup', event => {
		if (!scene || event.pointerId !== press?.id) return;
		const rect = hero.getBoundingClientRect();
		const short = Math.hypot(event.clientX-press.x, event.clientY-press.y)<7;
		press = null;
		if (!short) return;
		scene.interact((event.clientX-rect.left)/rect.width, (event.clientY-rect.top)/rect.height, null, paused || reduced.matches);
		if (paused || reduced.matches) paint(true);
	});
	hero.addEventListener('lostpointercapture', () => { drag = null; });
	hero.addEventListener('pointermove', event => {
		if (drag) {
			pan(drag.x - 13 * (event.clientX - drag.left) / hero.clientWidth,
				drag.y + 7 * (event.clientY - drag.top) / hero.clientHeight);
		} else if (scene && !exploring && !paused && !reduced.matches && event.pointerType === 'mouse') {
			pan((event.clientX / innerWidth - .5) * 1.6, (.5 - event.clientY / innerHeight) * .46);
		}
	});
	hero.addEventListener('pointerleave', () => {
		if (!exploring && scene && !paused) pan(0, 0);
	});
	document.addEventListener('keydown', event => {
		if (!exploring) return;
		if (event.key === 'Escape') {
			setExploring(false);
			explore.focus();
		}
		if (!event.repeat && ['c','s','w','f'].includes(event.key) && !event.ctrlKey && !event.metaKey) {
			scene.interact(.5,.5, event.key, paused || reduced.matches);
			if (paused || reduced.matches) paint(true);
		}
		if (event.target === slider || !event.key.startsWith('Arrow')) return;
		event.preventDefault();
		if (event.key === 'ArrowLeft') pan(target.x - .55, target.y);
		if (event.key === 'ArrowRight') pan(target.x + .55, target.y);
		if (event.key === 'ArrowUp') pan(target.x, target.y + .25);
		if (event.key === 'ArrowDown') pan(target.x, target.y - .25);
	});
	function fallback() {
		scene = null;
		if (exploring) setExploring(false);
		hero.classList.remove('live');
		hero.classList.add('fallback');
		duck.hidden = false;
		explore.hidden = true;
		duck.removeAttribute('style');
		resize();
	}
	let pending;
	async function launch() {
		try {
			if (!window.createMallardLake || !window.WebAssembly || !world.getContext('webgl2', {powerPreference:'low-power'})) return fallback();
			const lake = pending = window.createMallardLake(world, duck);
			await lake.ready;
			if (pending !== lake) return;
			pending = null;
			scene = lake;
			hero.classList.remove('fallback');
			hero.classList.add('live');
			resize();
			duck.hidden = explore.hidden = false;
		} catch (error) {
			console.warn('Using the illustrated lake.', error);
			fallback();
		}
	}
	world.addEventListener('webglcontextlost', event => {
		event.preventDefault();
		pending = null;
		fallback();
	});
	world.addEventListener('webglcontextrestored', launch);
	motion.addEventListener('click', () => { paused = !paused; update(); });
	launch().then(update);
	window.addEventListener('resize', resize);
	reduced.addEventListener('change', update);
	if ('IntersectionObserver' in window) {
		new IntersectionObserver(([entry]) => {
			// The fixed navigation can cover the last sliver of the hero.
			visible = entry.intersectionRatio >= .12;
			update();
		}, {threshold: [.12]}).observe(hero);
	}
	document.addEventListener('visibilitychange', update);

	// Only create audio hardware and schedule notes on opt-in.
	if (!window.AudioContext) return;
	let audio, master, timer, nextNote, beat;
	const chords = [[50, 57, 61, 66], [47, 54, 62, 69], [43, 50, 59, 66], [45, 52, 61, 64]];
	const melody = [78, 0, 76, 73, 0, 69, 0, 0, 71, 73, 74, 0, 73, 0, 69, 0,
		66, 0, 69, 71, 0, 74, 0, 78, 76, 0, 73, 0, 69, 0, 0, 0];
	function note(midi, at, length, volume) {
		const osc = audio.createOscillator();
		const gain = audio.createGain();
		osc.frequency.value = 440 * 2 ** ((midi - 69) / 12);
		gain.gain.setValueAtTime(0, at);
		gain.gain.linearRampToValueAtTime(volume, at + .06);
		gain.gain.exponentialRampToValueAtTime(.0001, at + length);
		osc.connect(gain).connect(master);
		osc.start(at);
		osc.stop(at + length);
	}
	function schedule() {
		nextNote = Math.max(nextNote, audio.currentTime);
		while (nextNote < audio.currentTime + 1) {
			if (beat % 8 === 0) {
				chords[beat / 8].forEach((pitch, i) => note(pitch, nextNote + .17 * i, 5.8, .058));
			}
			if (melody[beat]) note(melody[beat], nextNote, 2.9, .052);
			beat = (beat + 1) % melody.length;
			nextNote += .49;
		}
	}
	function waterfall() {
		// Filtered noise and a slow swell, panned toward the left bank.
		const loop = audio.createBuffer(1, audio.sampleRate * 5, audio.sampleRate);
		const samples = loop.getChannelData(0);
		for (let i = 0; i < samples.length; i++) {
			const swell = .8 + .16 * Math.sin(i / samples.length * Math.PI * 4);
			samples[i] = (Math.random() - .5) * .10 * swell;
		}
		const source = audio.createBufferSource();
		source.buffer = loop;
		source.loop = true;
		const filter = audio.createBiquadFilter();
		filter.type = 'lowpass';
		filter.frequency.value = 1850;
		const pan = audio.createStereoPanner();
		pan.pan.value = -.36;
		source.connect(filter).connect(pan).connect(master);
		source.start();
	}
	function setMusic(enabled) {
		sound.setAttribute('aria-pressed', enabled);
		sound.title = enabled ? 'Mute lake sounds' : 'Play lake sounds';
		sound.querySelector('use:last-child').setAttribute('href', enabled ? '#waves' : '#mute');
		if (enabled) {
			audio = new AudioContext();
			audio.resume();
			master = audio.createGain();
			master.connect(audio.destination);
			waterfall();
			nextNote = audio.currentTime;
			beat = 0;
			schedule();
			timer = setInterval(schedule, 400);
		} else {
			clearInterval(timer);
			master.gain.setTargetAtTime(0, audio.currentTime, .05);
			const old = audio;
			setTimeout(() => old.close(), 300);
		}
	}
	sound.hidden = false;
	sound.addEventListener('click', () => setMusic(sound.getAttribute('aria-pressed') !== 'true'));
	window.addEventListener('pagehide', () => {
		if (sound.getAttribute('aria-pressed') === 'true') setMusic(false);
	});
})();
