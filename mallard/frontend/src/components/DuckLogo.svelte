<script lang="ts">
  let { size = 28, class: className = '' }: { size?: number; class?: string } = $props();
</script>

<svg
  width={size}
  height={size}
  viewBox="0 0 32 32"
  fill="none"
  xmlns="http://www.w3.org/2000/svg"
  class={className}
  aria-hidden="true"
>
  <path
    d="M10.6 26.8c-4.4 0-7.5-2.7-7.5-6.4 0-3.2 2.3-5.6 5.7-6.2l5.3-1c.3-4.2 3.1-6.9 7-6.9 3.8 0 6.5 2.6 6.7 6.5l.1 1.2h2.9c1.2 0 1.9.8 1.9 1.8 0 1-.7 1.7-1.9 1.7h-3.1c-.9 5.1-4.6 9.3-10 9.3h-7.1Z"
    fill="currentColor"
  />
  <path
    d="M11.4 19.6c2.6-1.1 5.8-.9 8.4.8 1.7 1.1 3.2 2.9 3.9 4.9-1.5.9-3.5 1.5-5.6 1.5h-5.7c-1.5 0-2.8-.5-3.8-1.3.2-2.5 1.4-4.7 2.8-5.9Z"
    fill="var(--bg)"
    fill-opacity="0.22"
  />
  <circle cx="20.6" cy="10.7" r="1.35" fill="var(--bg)" />
  <circle cx="21" cy="10.3" r="0.42" fill="var(--text)" />
</svg>
