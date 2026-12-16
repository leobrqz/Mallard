(() => {
	'use strict';
	const hero = document.querySelector('.hero');
	const canvas = hero.querySelector('canvas');
	const ctx = canvas.getContext('2d');
	const duck = hero.querySelector('.swimmer');
	const motion = hero.querySelector('.motion');
	const sound = hero.querySelector('.sound');
	const portrait = matchMedia('(max-aspect-ratio: 9/10)');
	const reduced = matchMedia('(prefers-reduced-motion: reduce)');
	let visible = true;
	let paused = false;
	let frame;
	let time = 0;
	let last = 0;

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

	function resize() {
		canvas.width = canvas.clientWidth;
		canvas.height = canvas.clientHeight;
		if (!paused && !reduced.matches) draw(time);
	}
	function tick(now) {
		if (now - last >= 1000 / 30) {
			time += Math.min(now - last, 80) / 1000;
			last = now;
			draw(time);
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
		if (reduced.matches) ctx.clearRect(0, 0, canvas.width, canvas.height);
		if (visible && !document.hidden && !paused && !reduced.matches) frame = requestAnimationFrame(tick);
	}

	duck.hidden = false;
	duck.addEventListener('click', () => {
		const still = paused || reduced.matches;
		const heart = duck.querySelector('i');
		heart.getAnimations().forEach(animation => animation.cancel());
		heart.animate([
			{ opacity: 1, transform: 'translateY(0)' },
			{ opacity: 1, offset: .7 },
			{ opacity: 0, transform: still ? 'none' : 'translateY(-2.4rem)' }
		], 1150);
		if (!still) duck.querySelector('img').animate([
			{ transform: 'translateY(0)' }, { transform: 'translateY(-12px) rotate(-6deg)' },
			{ transform: 'translateY(0)' }
		], { duration: 420, easing: 'ease-out' });
	});
	motion.addEventListener('click', () => { paused = !paused; update(); });
	resize();
	update();
	window.addEventListener('resize', resize);
	reduced.addEventListener('change', update);
	if ('IntersectionObserver' in window) {
		new IntersectionObserver(([entry]) => {
			visible = entry.isIntersecting;
			update();
		}).observe(hero);
	}
	document.addEventListener('visibilitychange', update);

	// A quiet original loop. Only create audio hardware and schedule notes on opt-in.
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
	function setMusic(enabled) {
		sound.setAttribute('aria-pressed', enabled);
		sound.title = enabled ? 'Mute music' : 'Play music';
		sound.querySelector('use:last-child').setAttribute('href', enabled ? '#waves' : '#mute');
		if (enabled) {
			audio = new AudioContext();
			audio.resume();
			master = audio.createGain();
			master.connect(audio.destination);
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
