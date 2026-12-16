(() => {
	'use strict';
	const $ = selector => document.querySelector(selector);
	const reduced = matchMedia('(prefers-reduced-motion: reduce)');
	const header = $('.masthead');
	const menu = $('.menu');
	const links = [...document.querySelectorAll('nav a')];
	const sections = links.map(link => $(link.hash));

	function showMenu(open) {
		header.classList.toggle('open', open);
		menu.setAttribute('aria-expanded', open);
	}

	menu.hidden = false;
	menu.addEventListener('click', () => showMenu(!header.classList.contains('open')));
	document.addEventListener('click', event => {
		if (!menu.contains(event.target)) showMenu(false);
	});
	header.addEventListener('focusout', event => {
		if (!header.contains(event.relatedTarget)) showMenu(false);
	});
	document.addEventListener('keydown', event => {
		if (event.key === 'Escape' && header.classList.contains('open')) {
			showMenu(false);
			menu.focus();
		}
	});
	matchMedia('(max-width: 840px)').addEventListener('change', () => showMenu(false));

	function updateHeader() {
		header.classList.toggle('raised', scrollY > 60);
		const bottom = scrollY + innerHeight >= document.documentElement.scrollHeight - 2;
		const active = bottom ? sections.length - 1 :
			sections.findLastIndex(section => section.getBoundingClientRect().top < innerHeight * .35);
		links.forEach((link, i) => {
			if (i === active) link.setAttribute('aria-current', 'location');
			else link.removeAttribute('aria-current');
		});
	}
	window.addEventListener('scroll', updateHeader, { passive: true });
	window.addEventListener('resize', updateHeader);
	updateHeader();

	// Screen names also identify the local screenshots.
	const monitor = $('.monitor');
	const screen = $('.monitor img');
	const caption = $('#caption');
	const views = [...document.querySelectorAll('.views button')];
	const dialog = $('dialog');
	const zoom = $('.zoom');
	const magnify = $('.magnify');
	const full = $('.zoom img');
	const slides = [
		[$('#caption h2').textContent, $('#caption p').textContent, screen.alt],
		['“Can you stop the rain?”',
			'Type in the live console for command suggestions. Add the Paper bridge to get completions from your plugins too.',
			'Live console suggesting online players and selectors for a command.'],
		['“Who played last night?”',
			'Look up recent sessions, check playtime and see who’s online now. Manage the whitelist from the same page.',
			'Player profiles showing session history, playtime and a 30-day activity chart.'],
		['“Why did it lag?”',
			'Click a spike in the performance timeline. Read the console lines and alerts from that moment alongside CPU, memory and player counts.',
			'Performance event correlation showing the closest sample, alerts and console logs.'],
		['“Can we keep both?”',
			'Browse your worlds, make a backup or rename one before you switch. Find your plugins and their recovery copies here too.',
			'Worlds and plugins page with four worlds, file controls and backup actions.'],
		['“Can we undo that?”',
			'Pick a save from before the lava incident. Download the archive or restore it straight from Mallard.',
			'Backup policy and three dated archives with download and restore controls.']
	];
	// Stack captions in one grid cell so longer questions never move the controls.
	const captions = slides.map(([title, description], index) => {
		const slide = document.createElement('div');
		const heading = document.createElement('h2');
		const text = document.createElement('p');
		heading.textContent = title;
		text.textContent = description;
		slide.append(heading, text);
		slide.style.visibility = index === 0 ? 'visible' : 'hidden';
		return slide;
	});
	caption.replaceChildren(...captions);
	let current = 0;

	function showSlide(index) {
		current = (index + views.length) % views.length;
		const name = views[current].textContent;
		const alt = slides[current][2];
		const path = './assets/tour/' + name.toLowerCase() + '.png';
		views.forEach((button, i) => button.setAttribute('aria-pressed', i === current));
		$('#position').textContent = '0' + (current + 1) + ' / 0' + views.length;
		captions.forEach((slide, i) => { slide.style.visibility = i === current ? 'visible' : 'hidden'; });
		$('.titlebar span').textContent = 'mallard / ' + name.toLowerCase();
		monitor.href = path;
		monitor.setAttribute('aria-label', 'Enlarge mallard / ' + name.toLowerCase() + ' screenshot');
		screen.alt = full.alt = alt;
		screen.src = full.src = path;
		$('dialog strong').textContent = name;
		setZoom(false);
		if (!reduced.matches) {
			for (const element of dialog.open ? [full] : [caption, screen]) {
				element.animate([{ opacity: .4, transform: 'translateY(6px)' }, { opacity: 1, transform: 'none' }],
					{ duration: 260, easing: 'ease-out' });
			}
		}
	}
	$('.arrows').hidden = $('.views').hidden = false;
	views.forEach((button, i) => button.addEventListener('click', () => showSlide(i)));
	document.querySelectorAll('[data-step]').forEach(button => {
		button.addEventListener('click', () => showSlide(current + Number(button.dataset.step)));
	});
	document.addEventListener('keydown', event => {
		if ((!dialog.open && !event.target.closest('.tour')) || zoom.classList.contains('magnified')) return;
		if (event.altKey || event.metaKey || event.ctrlKey) return;
		if (event.key === 'ArrowLeft') showSlide(current - 1);
		if (event.key === 'ArrowRight') showSlide(current + 1);
	});
	let startX, swiped;
	monitor.addEventListener('pointerdown', event => {
		startX = event.clientX;
		swiped = false;
	});
	monitor.addEventListener('pointercancel', () => { startX = undefined; });
	monitor.addEventListener('pointerup', event => {
		if (startX !== undefined && Math.abs(startX - event.clientX) > 45) {
			swiped = true;
			showSlide(current + Math.sign(startX - event.clientX));
		}
		startX = undefined;
	});
	monitor.addEventListener('click', event => {
		if (event.detail && swiped) {
			event.preventDefault();
		} else if (dialog.showModal && !event.ctrlKey && !event.metaKey) {
			event.preventDefault();
			dialog.showModal();
			showSlide(current);
		}
	});
	$('.close').addEventListener('click', () => dialog.close());
	dialog.addEventListener('click', event => {
		if (event.target === dialog) dialog.close();
	});
	dialog.addEventListener('close', () => setZoom(false));
	zoom.tabIndex = 0;
	zoom.setAttribute('aria-label', 'Zoom screenshot with Enter or Space');
	function setZoom(enlarged, x = .5, y = .5) {
		zoom.classList.toggle('magnified', enlarged);
		magnify.title = enlarged ? 'Zoom out' : 'Zoom in';
		magnify.setAttribute('aria-label', magnify.title);
		if (enlarged) {
			zoom.scrollTo(full.width * x - zoom.clientWidth / 2, full.height * y - zoom.clientHeight / 2);
		} else zoom.scrollTo(0, 0);
	}
	function toggleZoom(x, y) {
		setZoom(!zoom.classList.contains('magnified'), x, y);
	}
	magnify.addEventListener('click', () => toggleZoom());
	full.addEventListener('click', event => toggleZoom(event.offsetX / full.width, event.offsetY / full.height));
	zoom.addEventListener('keydown', event => {
		if (event.key === 'Enter' || event.key === ' ') {
			event.preventDefault();
			toggleZoom();
		}
	});

	const platforms = [...document.querySelectorAll('.platforms button')];
	const archive = $('.archive');
	const code = $('pre code');
	const copy = $('#copy-commands');
	const copied = $('#copied');
	const windows = { link: archive.href, commands: code.textContent, intro: $('#instruction').innerHTML };
	const linux = {
		link: $('.small-links a').href,
		intro: 'Extract the source ZIP. With Python 3.11+ and Node.js 20+ installed, open a terminal in the folder containing <code>main.py</code>.',
		commands: [
			'(cd mallard/frontend && npm ci && npm run build)',
			'python3 -m venv venv',
			'./venv/bin/python -m pip install -r requirements.txt',
			'./venv/bin/python main.py -d'
		].join('\n')
	};
	$('.platforms').hidden = copy.hidden = false;
	platforms.forEach((button, i) => {
		button.addEventListener('click', () => {
			const setup = i ? linux : windows;
			platforms.forEach(other => other.setAttribute('aria-pressed', other === button));
			archive.href = setup.link;
			$('.archive span').textContent = i ? 'Linux source ZIP' : 'Windows portable ZIP';
			code.textContent = setup.commands;
			$('#instruction').innerHTML = setup.intro;
			copied.textContent = '';
		});
	});
	let timeout;
	copy.addEventListener('click', async () => {
		clearTimeout(timeout);
		try {
			await navigator.clipboard.writeText(code.textContent);
			copied.textContent = 'Commands copied';
		} catch {
			const range = document.createRange();
			range.selectNodeContents(code);
			const selection = window.getSelection();
			selection.removeAllRanges();
			selection.addRange(range);
			copied.textContent = 'Commands selected. Use Copy.';
		}
		timeout = setTimeout(() => { copied.textContent = ''; }, 3000);
	});

	// Only enhance elements outside the initial viewport. Content stays visible without JS.
	if ('IntersectionObserver' in window && !reduced.matches) {
		const reveal = new IntersectionObserver(entries => {
			for (const entry of entries) {
				if (!entry.isIntersecting) continue;
				reveal.unobserve(entry.target);
				if (!reduced.matches) entry.target.animate(
					[{ opacity: .12, transform: 'translateY(24px)' }, { opacity: 1, transform: 'none' }],
					{ duration: 580, easing: 'cubic-bezier(.22,.72,.18,1)' });
			}
		}, { threshold: .06 });
		document.querySelectorAll('.tour-stage, .tools article, .install .wrap > div, .faq .wrap').forEach(el => reveal.observe(el));
	}
})();
