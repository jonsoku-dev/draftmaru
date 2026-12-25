# Little Hands UI contract

Members choose a session and book, join the waitlist, cancel, or change it with Django forms. Operators manage capacity, participants, and the change history in the same database. This page describes how the screens look and what each template receives. The URLs, models, and forms are in the [architecture](../ARCHITECTURE.md).

## Visual direction

- **Colors:** a paper background, cream panels, rust red for actions, and dark green for confirmed states. The app looks calm, and no decoration gets in the way of work.
- **Focus:** On the member's first screen, a large Korean heading and a photo of a white coffee cup on red. On operator screens, tables and numbers.
- **Photo:** It shows a white cup with a long shadow on red. Do not describe it as wood, beans, or the workshop. Its corners are square.
- **Font:** Hahmlet as local WOFF2, Regular 400 for text and Bold 700 for headings. Sources are in `static/littlehands/sources.json` and the license is in `static/littlehands/fonts/OFL.txt`.
- **Content:** no invented address, opening hours, reviews, or statistics.

[Design tokens](tokens.json) own the shared colors, spacing, and fonts. The [style graph](stylesheet.json) owns the selectors and properties of each screen. Run `python3 -B design/publish_styles.py --write` in the app folder to create the CSS and theme color template, or without `--write` to check them.

## Server and screens

- Every booking change is a server form with CSRF. JavaScript only shows a "submitting" message, and the whole flow works without it.
- Django renders password fields and never fills them again.
- The CSP allows no inline script, style, or event handler.

| Template | Contract |
| --- | --- |
| `base.html` | Member menu, operator menu by permission, `notifications_unread` count, sign-out by POST. The footer shows the environment only with `service_staging`. |
| `booking/session_list.html` | `sessions` page and `page_obj`, with real price, capacity, and free seats. Has an empty state and paging. |
| `booking/session_detail.html` | `session`, `reserve_form`, `remaining`, `waitlist_count`, `can_reserve`. A session that was cancelled, has started, or belongs to an inactive course shows a notice and no form. The waitlist consent is a Django checkbox. A full session explains the waitlist. |
| `booking/reserve_review.html` | Each checked field of `reserve_form` with `as_hidden`, the group size, the total, and buttons to submit or go back. The server decides the status. |
| `booking/booking_detail.html` | `booking`, `can_cancel`, `can_reschedule`. Text shows confirmed, waitlisted, or cancelled. `booking.total_price` uses the price at booking time. |
| `booking/cancel.html` | Hidden revision and request ID from `action_form`, with buttons to cancel or keep the booking. |
| `booking/reschedule.html` | Session choice from the server's `form`, and a note when `sessions` is empty. It explains that the original booking stays if the new session has no room. |
| `booking/conflict.html` | The 409 or 400 message, form errors, and the `recovery_url` from the server. It has no button that repeats the POST. |
| `booking/notifications.html` | `notifications` page. Each notification has its own `request_id` UUID. The page does not suggest that an email was sent. |
| `staff/dashboard.html` | `session_count`, `capacity`, `confirmed_count`, and `waitlisted_count` in `stats` cover upcoming sessions. `date`, `count`, and `bar_width` in `daily_counts` cover bookings created in the last 7 days, including those canceled later. Bars go from 0 to 100, with the date and count as text. |
| `staff/session_form.html` | `SessionForm`. It explains that time, room, and course cannot change after the first booking, and which bookings a new price affects. |
| `staff/session_detail.html` | Separate pages of confirmed and waitlisted members, and `cancel_form` with a required reason. The list shows only the member name, group size, price at booking, and booking number. |
| `staff/audit.html` | `events` page with actor, action, before, and after. Read-only. |
| `403.html`, `404.html`, `500.html` | Error pages with a link back |

## Components and accessibility

Shared parts are server includes: form, busy, status, booking_facts, staff_nav, pagination, roster_table, and session_table. Forms use label-for, Django error lists, `aria-invalid`, `aria-describedby`, and an error summary with links to the fields. `safe` is allowed only for the `help_text` of Django and app forms. All user input is escaped.

- Links and actions are at least 44 px. Form fields and buttons are 48 px by default.
- There is a skip link and a visible 3 px focus ring.
- A status always has text. Tables have a caption and `th` scope.
- At 760 px, the hero and split layouts become one column, and tables scroll sideways. At 359 px and below, the margin is 16 px and schedule rows use one column.
- Smooth scrolling is off when the system asks for reduced motion.
- There are screens for errors, empty lists, full sessions, the waitlist, cancellations, bookings that cannot change, and outdated revisions.

## Attributes for measuring

Important text and areas have `data-native-key` and `data-native-type=text|surface|image|control`. Links and buttons also have `data-action`. The key of a repeated row contains the database key or the public booking UUID. These attributes identify elements for the capture. They do not show that a layout was measured or that Figma matches it. Capture each GET and POST state separately. Hidden form fields do not become layers.

Check the app in a browser at 320, 390, and 1200 px, with the keyboard, for contrast, and in Figma. This page does not record such checks. See the [verification record](VERIFICATION.md).
