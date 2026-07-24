---
name: Kinetic Gateway
colors:
  surface: '#131313'
  surface-dim: '#131313'
  surface-bright: '#3a3939'
  surface-container-lowest: '#0e0e0e'
  surface-container-low: '#1c1b1b'
  surface-container: '#201f1f'
  surface-container-high: '#2a2a2a'
  surface-container-highest: '#353534'
  on-surface: '#e5e2e1'
  on-surface-variant: '#c2c6d6'
  inverse-surface: '#e5e2e1'
  inverse-on-surface: '#313030'
  outline: '#8c909f'
  outline-variant: '#424754'
  surface-tint: '#adc6ff'
  primary: '#adc6ff'
  on-primary: '#002e6a'
  primary-container: '#4d8eff'
  on-primary-container: '#00285d'
  inverse-primary: '#005ac2'
  secondary: '#c6c6ca'
  on-secondary: '#2f3034'
  secondary-container: '#48494c'
  on-secondary-container: '#b8b8bc'
  tertiary: '#ffb786'
  on-tertiary: '#502400'
  tertiary-container: '#df7412'
  on-tertiary-container: '#461f00'
  error: '#ffb4ab'
  on-error: '#690005'
  error-container: '#93000a'
  on-error-container: '#ffdad6'
  primary-fixed: '#d8e2ff'
  primary-fixed-dim: '#adc6ff'
  on-primary-fixed: '#001a42'
  on-primary-fixed-variant: '#004395'
  secondary-fixed: '#e2e2e6'
  secondary-fixed-dim: '#c6c6ca'
  on-secondary-fixed: '#1a1c1f'
  on-secondary-fixed-variant: '#45474a'
  tertiary-fixed: '#ffdcc6'
  tertiary-fixed-dim: '#ffb786'
  on-tertiary-fixed: '#311400'
  on-tertiary-fixed-variant: '#723600'
  background: '#131313'
  on-background: '#e5e2e1'
  surface-variant: '#353534'
  background-deep: '#050505'
  surface-stroke: '#1f1f1f'
  text-muted: '#a1a1aa'
  accent-glow: rgba(59, 130, 246, 0.15)
typography:
  display-lg:
    fontFamily: Inter
    fontSize: 48px
    fontWeight: '600'
    lineHeight: '1.1'
    letterSpacing: -0.04em
  display-lg-mobile:
    fontFamily: Inter
    fontSize: 32px
    fontWeight: '600'
    lineHeight: '1.2'
    letterSpacing: -0.02em
  headline-md:
    fontFamily: Inter
    fontSize: 24px
    fontWeight: '500'
    lineHeight: '1.4'
    letterSpacing: -0.01em
  body-lg:
    fontFamily: Inter
    fontSize: 18px
    fontWeight: '400'
    lineHeight: '1.6'
    letterSpacing: 0em
  body-md:
    fontFamily: Inter
    fontSize: 16px
    fontWeight: '400'
    lineHeight: '1.6'
    letterSpacing: 0em
  label-sm:
    fontFamily: Inter
    fontSize: 13px
    fontWeight: '500'
    lineHeight: '1'
    letterSpacing: 0.02em
rounded:
  sm: 0.25rem
  DEFAULT: 0.5rem
  md: 0.75rem
  lg: 1rem
  xl: 1.5rem
  full: 9999px
spacing:
  container-max: 1280px
  gutter: 24px
  margin-desktop: 64px
  margin-mobile: 20px
  section-gap: 120px
---

## Brand & Style
The design system for Kinetic Gateway is rooted in **Modern Minimalism** with a focus on "Atmospheric Depth." It draws inspiration from high-end AI interfaces and curated digital galleries, prioritizing the user's focus through generous whitespace and a reduction of visual noise. 

The brand personality is sophisticated, calm, and intellectually premium. It avoids the "utilitarian" look of standard SaaS in favor of a lifestyle-focused, consumer-centric aesthetic. Motion should be fluid and decelerated, echoing the "kinetic" nature of the name while maintaining a sense of permanence and quality.

## Colors
The palette is dominated by a "Deep Charcoal" ecosystem. We utilize `#050505` for the base canvas to provide an infinite depth, while `#0f0f0f` acts as the primary surface color for cards and containers. 

The primary accent is a refined blue, used sparingly for critical actions and focus states. High-contrast white is reserved strictly for primary headings and active states, while secondary text uses a muted zinc to maintain the low-energy, premium feel of the interface.

## Typography
We use **Inter** for its neutral, architectural quality. To achieve the "premium" feel, we employ tight letter-spacing on larger display type and generous line-heights for body copy. 

Type hierarchy should be established primarily through weight and color (switching from white to muted zinc) rather than dramatic size changes. This keeps the interface feeling "flat" and sophisticated. Display sizes should always use a semi-bold weight with negative tracking to feel "custom-set."

## Layout & Spacing
This design system utilizes a **Fixed Grid** approach for desktop content to ensure a gallery-like presentation, transitioning to a fluid layout for mobile devices. 

The rhythm is intentionally "airy." Vertical rhythm should follow an 8px square grid, but section spacing is significantly larger than industry standards (using 120px+ gaps) to evoke a sense of luxury and exclusivity. On mobile, we reduce margins but maintain high internal padding within components to ensure touch targets feel approachable and soft.

## Elevation & Depth
Depth is conveyed through **Low-Contrast Outlines** and subtle tonal shifts rather than traditional shadows. 

1.  **Base Layer:** `#050505` (The infinite canvas).
2.  **Surface Layer:** `#0f0f0f` with a `1px` solid border of `#1f1f1f`.
3.  **Active/Hover State:** A very soft, low-spread outer glow using `accent-glow` to simulate a backlit screen effect.

Avoid using shadows with a blur radius higher than 4px; depth should feel like physical glass layers stacked closely together rather than objects floating in space.

## Shapes
We use **Rounded (Level 2)** as the standard. This translates to `1rem` (16px) for standard cards and `2rem` (32px) for large containers. 

This generous rounding is essential to the "consumer-focused" feel, softening the technical nature of the charcoal palette. Interactive elements like buttons and input fields should strictly adhere to the `rounded-lg` or `rounded-xl` tokens to maintain a cohesive, "liquid" geometry across the system.

## Components

### Buttons
Primary buttons use the accent blue with white text, featuring high horizontal padding (e.g., `px-8`). Secondary buttons are ghost-style with the `#1f1f1f` border. All buttons should have a subtle transition on hover, slightly increasing the border brightness.

### Cards
Cards are the heart of the system. They feature a `#0f0f0f` background and a `#1f1f1f` border. Content inside cards should have generous padding (minimum `32px`) to ensure the "airy" feel is preserved even within containers.

### Input Fields
Inputs are minimal: a simple bottom border or a subtle ghost-outline that illuminates to the primary accent blue when focused. Typography within inputs should match `body-md`.

### Chips & Tags
Used for categorization, chips should be pill-shaped with a background that is only slightly lighter than the surface (`#1a1a1a`), using `label-sm` typography.

### Progress & Loading
Use thin, 2px lines for progress bars. Animations should be "linear-to-ease-out" to mimic kinetic movement, maintaining the premium brand promise.