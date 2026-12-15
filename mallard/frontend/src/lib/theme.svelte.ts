export type Theme = 'dark' | 'light';

function initial(): Theme {
  if (typeof document !== 'undefined' && document.documentElement.dataset.theme === 'light') {
    return 'light';
  }
  return 'dark';
}

export const themeState = $state<{ theme: Theme; menuOpen: boolean }>({
  theme: initial(),
  menuOpen: false
});

export function applyTheme(theme: Theme) {
  themeState.theme = theme;
  if (typeof document !== 'undefined') {
    document.documentElement.dataset.theme = theme;
    document.documentElement.style.colorScheme = theme;
    try {
      localStorage.setItem('mallard-theme', theme);
    } catch {
      // storage can be unavailable in private windows
    }
  }
}

export function toggleTheme() {
  applyTheme(themeState.theme === 'dark' ? 'light' : 'dark');
}

applyTheme(initial());
