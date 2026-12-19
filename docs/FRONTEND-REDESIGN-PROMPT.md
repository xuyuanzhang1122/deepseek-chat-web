# Frontend redesign: DeepSeek Chat Web (Lobe UI + motion)

You are coding on this box. Project root: `/workspace/deepseek-chat-web`.
Work mainly under `frontend/`. Drive changes with careful diffs. Keep backend APIs unchanged.

## Critical root cause (fix FIRST)
`frontend/src/main.tsx` currently imports:
```
import '@lobehub/ui/theme.css';
import '@lobehub/ui/global.css';
```
It is MISSING `@lobehub/ui/style.css`. Per `@lobehub/ui` 6.31.0 README, BOTH `theme.css` AND `style.css` are required. StyleX atomic classes (e.g. `lb1y0btm7`) live in `style.css` (~318KB). Without it, Buttons/Inputs render as native browser controls and overlays lose positioning — matching the user's broken screenshots in `frontend-redesign-shots/`.

Add:
```
import '@lobehub/ui/theme.css';
import '@lobehub/ui/style.css';
import '@lobehub/ui/global.css';
import './styles/app.css';
```

Do NOT stop at the CSS import. Redesign the UI thoroughly.

## Bug screenshots (open and understand)
- `frontend-redesign-shots/bug-actions.png` + `bug-actions-2.png`: message action labels/buttons overlap wrapped Chinese text.
- `frontend-redesign-shots/bug-settings.png`: settings panel translucent/unpositioned, overlaps sidebar ("账号与偏好设置" over "DeepSeek Chat"), duplicated labels, native-looking controls.

## Design goals
Make it feel like ChatGPT / Claude / DeepSeek official chat / LobeChat:
1. Actually styled Lobe UI components (after style.css).
2. Desktop: left conversation sidebar, centered readable message column (~max 800–880px content), composer pinned bottom, message actions in normal flow UNDER the message (never overlapping text), settings as proper Modal/Drawer with dimmed backdrop and opaque panel.
3. Mobile (<=768px): sidebar becomes overlay Drawer from menu button; full-width messages; composer respects safe-area + keyboard; tap targets >=40px; no horizontal scroll; settings usable.
4. Login/register: polished centered card, Lobe Input/InputPassword/Button, Segmented for login/register switch, invite code on register, small original SVG accent (stroke-draw or soft glow) that does not block the form.
5. Empty state + streaming indicator: original subtle SVG motion.
6. Keep ALL existing behavior: auth, invite code, sessions, resumable SSE, stop/regenerate/edit, attachments, export, artifacts, model/thinking controls.
7. No secrets in code/logs. No nginx host config changes. Automated tests stay mocked (no live DeepSeek).

## Motion language (inspiration ONLY — do not copy brands/logos/assets)
References already cloned:
- `/workspace/ui-motion-refs/xilo-opus-video` (craft rules: skills/xilo-opus-video/references/craft-rules.md)
- `/workspace/ui-motion-refs/lemo-opuscar`
- `/workspace/ui-motion-refs/mg-styles-15`
- `/workspace/ui-motion-refs/Wattter_openSkills/wattter_skills/wtt-code-video-studio`

Use as motion language only: SVG stroke-draw, gentle morph, soft aurora/glass light, spring easing. Product must remain a clean chat UI, NOT a video title sequence. Motion: subtle, short, interruptible. Respect `prefers-reduced-motion`. No looping decoration that fights reading. No layout shift from animation. Project already has `motion` package.

## Use real Lobe components
Inspect installed package exports before using. Available and relevant:
- From `@lobehub/ui`: Button, ActionIcon, ActionIconGroup, Segmented, Modal, Drawer, SideNav/DraggableSideNav, Markdown, Avatar, Empty, Tooltip, Alert, Flexbox, Center, ConfigProvider, ThemeScope, cssVar, setLobeTheme, Input, InputPassword, Select, Switch, Spin, Text, etc.
- From `@lobehub/ui/chat`: ChatList, ChatItem, ChatInputArea, ChatHeader, EditableMessage, LoadingDots, MessageInput, BackBottom where they fit cleanly.

Prefer Lobe chat components where they fit without breaking existing store/SSE architecture. If ChatList/ChatItem fight our artifact/SSE model too hard, keep custom message renderer but style it with Lobe Markdown, ActionIconGroup, Avatar, etc. Composer can wrap ChatInputArea or keep ChatComposer but visually match LobeChat.

## Concrete UI fixes required
### Message actions (`MessageItem.tsx`)
- Put action row (copy / regenerate / export) in a dedicated flex row UNDER message content with clear gap.
- Never absolute-position action labels over text.
- On hover (desktop) show actions; on mobile always show compact ActionIcon row (or reveal on tap) without overlapping.
- Chinese labels must not stack vertically into the text column — use icons + Tooltip, or horizontal labels with enough width.

### Settings (`SettingsModal.tsx`)
- Use Lobe `Modal` (or Drawer on mobile) with proper open/close, opaque panel, dimmed backdrop covering entire viewport including sidebar.
- No duplicated titles; no see-through sidebar text.
- Form fields: Lobe Select/Switch/InputPassword clearly laid out.
- Footer: logout / cancel / save without collision.

### Sidebar + mobile (`Sidebar.tsx`, `App.tsx`, `ChatHeader.tsx`)
- Desktop: fixed/sticky left rail.
- Mobile: hide rail; hamburger opens Drawer overlay; selecting a session closes drawer.
- Header shows menu on mobile; title truncates cleanly.

### Auth (`AuthPage.tsx`)
- Segmented for 登录/注册.
- Soft gradient or aurora background + centered glass/card.
- Small original SVG logo animation (stroke draw once on mount, then idle soft glow). Reduced motion = static.
- Form spacing, focus rings, primary CTA block button.

### Empty / streaming
- Empty chat: friendly Empty + short SVG pulse/stroke.
- Streaming: LoadingDots or subtle typing indicator without layout jump.

### CSS (`styles/app.css`)
- Layout utilities: app shell grid, sidebar width, message column, safe-area padding, mobile breakpoints.
- Fix any overflow/z-index for modal layers.
- `prefers-reduced-motion` media query.

## Tests
Update existing frontend tests if selectors/structure change. Keep mocks. Must pass:
```
cd /workspace/deepseek-chat-web/frontend
npm run type-check
npx vitest run
npm run build
```
After build, confirm `dist/assets/*.css` contains StyleX classes used by buttons (search for a class like `lb1` prefixes / previously missing `lb1y0btm7` or similar from built CSS). Grep built CSS for substantial StyleX content (file should be much larger than before ~103KB — expect hundreds of KB when style.css is included).

## Screenshots (local)
After build passes, use headless Chrome to screenshot:
```
mkdir -p /workspace/deepseek-chat-web/frontend-redesign-shots
# Serve preview if needed:
# npx vite preview --host 127.0.0.1 --port 4173
google-chrome --headless --disable-gpu --window-size=1440,900 --screenshot=/workspace/deepseek-chat-web/frontend-redesign-shots/local-login-desktop.png http://127.0.0.1:4173/
google-chrome --headless --disable-gpu --window-size=390,844 --screenshot=/workspace/deepseek-chat-web/frontend-redesign-shots/local-login-mobile.png http://127.0.0.1:4173/
```
If you can render chat shell without live model (e.g. temporary mock auth in preview ONLY — do not commit mock auth), also capture chat layout, settings overlay, message actions. Otherwise login screens + verify computed styles / CSS presence is enough for local step.

## Deploy (frontend only)
SSH host alias: `ds-chat-host` (= 43.159.135.92).
1. rsync/scp only frontend changes (and compose if needed) to `ds-chat-host:/home/ubuntu/deepseek-chat-web`
2. On host: rebuild/restart ONLY the frontend container, e.g. `docker compose build frontend && docker compose up -d frontend`
3. Do NOT recreate postgres volumes, do NOT print `.env`, do NOT touch other nginx sites or host nginx config.
4. After deploy, screenshot https://chatai.xumy.art/ at 1440x900 and 390x844 into `frontend-redesign-shots/prod-login-desktop.png` and `prod-login-mobile.png`. Confirm HTTPS returns 200.
5. Look at the screenshots (read the image files) and fix if still broken/unstyles.

## Git
Commit locally in `/workspace/deepseek-chat-web` with a clear message. Do NOT push to GitHub.

## When done
Print a short summary: CSS root cause, UI changes, test results, screenshot absolute paths, and whether production shows styled UI.

Start implementing now.