# Little Hands architecture

Little Hands is a separate Django service in which members and operators work with the same booking data. It does not share dependencies with Draftmaru. Members pay at the workshop, so the app has no online payment and sends no messages. Acceptance tests use the same engine as production, InnoDB in MySQL 9.7 LTS, with isolated data.

## Who owns what

- `booking/models.py` and the migrations own the data and the database constraints.
- `booking/services.py` is the only path that writes bookings, cancellations, changes, waitlist promotions, and capacity.
- Django handles sessions, CSRF, password hashes, and group permissions. A member sees and changes only their own bookings. Operators use their own screens.
- The Django admin cannot change bookings, sessions, the waitlist, or audit records.
- `templates/` and `static/` show real server responses. The browser never stores bookings or shows a result that the server did not return.
- `design/graph.json` links requirements, screens, actions, code, and evidence. Figma holds an editable design and prototype. It does not run server transactions.

## Data

| Model | Main fields |
| --- | --- |
| Course | title, slug, summary, description, duration_minutes, price_krw, active, cancellation_cutoff_minutes |
| Room | name, capacity |
| ClassSession | course, room, starts_at, ends_at, capacity, price_krw, cancellation_cutoff_minutes, revision, status scheduled/cancelled |
| Booking | public_id UUID, member, session, quantity, status confirmed/waitlisted/cancelled, revision, queued_at, unit_price_krw |
| Operation | actor, request_id UUID, action, fingerprint, result. actor+request_id is unique |
| AuditEvent | actor, action, booking/session identity, safe before/after facts, created_at. Cannot be changed |
| Notification | member, event_key, title, message, booking identity, read_at. member+event_key is unique |

- The revision of a session goes up when its time, room, capacity, or other conditions change. A change in the number of free seats does not change it, so consent to join the waitlist stays valid.
- The revision of a booking goes up with every change of status, quantity, or session.
- A booking stores the price at the time of booking. Later price changes do not affect it.
- A session copies `cancellation_cutoff_minutes` from its course when it is created. Later changes to the course do not affect existing sessions, and screens and services use the session's value. The migration `booking/migrations/0003_session_cancellation_policy.py` filled in the value for older sessions.
- `Notification.request_id` is not a database field. The `notifications` view adds a UUID to each object, and the template sends it as a hidden input. `notification_read` checks it with `RequestForm` and passes it to `services.read_notification`. `Operation` keeps the result.

## Write rules

1. Check the member, the permission, and the form. [The booking policy](booking/policy.json) sets the smallest and largest group in `groupSize`. A group cannot exceed the capacity of the session. To change this range, also ship a migration for the database constraints.
2. Check the `request_id` and a fingerprint of the action and values. The same ID with the same request returns the same result. The same ID with a different request returns 409.
3. Lock the request row of the account, then the sessions in ascending ID order, then the bookings. If the session or revision of a booking changed before the lock, stop with a conflict.
4. Check the capacity and the cancellation and change policy. A failed check changes nothing.
5. Save the booking, audit record, notification, and operation result in one transaction.

When a session is full, only members who agree to it join the waitlist. A new request cannot pass people who are already waiting. After a cancellation, the first group in the queue moves up when it fits. A smaller group behind it never jumps ahead.

A member can move a booking only to another session of the same course. If the new session has no room, the original booking stays. One account can book for several people, so overlapping times in other sessions are allowed.

InnoDB triggers reject sessions that overlap in the same room. They lock one row per room and update a helper table of intervals in the same transaction. The web account cannot access that table. A nullable generated column and a unique key prevent duplicate active bookings. End times and quantities also have database constraints.

## Views and templates

Every POST has a CSRF check. POSTs that change bookings, sessions, or notifications use `request_id`, so a repeated request has no second effect. Changing or canceling a booking also sends the booking's `expected_revision`. A new booking sends the revision of the session.

`RescheduleForm.target_session_id` renders as `PaintedRadioSelect`, and each option value is `<session ID>:<session revision>`. The form splits it into `target_session_id` and `target_revision`. The service checks the target, revision, permission, and capacity. The form accepts a well-formed value that is no longer in the list, so that a repeated POST can return its first result.

| Result | Status |
| --- | --- |
| Change saved | 302 to the detail page |
| Conflict | 409 |
| Booking of another member | 404 |
| Missing operator permission | 403 |

A GET to `cancel` or `reschedule` for a booking that cannot change redirects to the detail page. A POST does not redirect, so that the service can return the result of a request that already succeeded. The service still checks new requests.

| URL name | Method and path | Template and context |
| --- | --- | --- |
| session_list | GET `/` | `booking/session_list.html`: sessions, courses |
| session_detail | GET `/sessions/<int:pk>/` | `booking/session_detail.html`: session, reserve_form, remaining, waitlist_count, can_reserve |
| reserve_preview | POST `/sessions/<int:pk>/review/` | `booking/reserve_review.html`: session, reserve_form, quantity, total_price |
| reserve | POST `/sessions/<int:pk>/reserve/` | Redirects to booking_detail after the checks |
| my_bookings | GET `/bookings/` | `booking/my_bookings.html`: bookings |
| booking_detail | GET `/bookings/<uuid:public_id>/` | `booking/booking_detail.html`: booking, can_cancel, can_reschedule |
| cancel | GET/POST `/bookings/<uuid:public_id>/cancel/` | `booking/cancel.html`: booking, action_form |
| reschedule | GET/POST `/bookings/<uuid:public_id>/reschedule/` | `booking/reschedule.html`: booking, form, sessions |
| notifications | GET `/notifications/` | `booking/notifications.html`: notifications, page_obj, and a temporary request_id on each object |
| notification_read | POST `/notifications/<int:pk>/read/` | Marks only the member's own notification as read |
| staff_dashboard | GET `/staff/` | `staff/dashboard.html`: sessions, stats, daily_counts |
| staff_sessions | GET `/staff/sessions/` | `staff/session_list.html`: sessions |
| staff_session_create | GET/POST `/staff/sessions/new/` | `staff/session_form.html`: form |
| staff_session_edit | GET/POST `/staff/sessions/<int:pk>/edit/` | `staff/session_form.html`: form, session |
| staff_session_detail | GET `/staff/sessions/<int:pk>/` | `staff/session_detail.html`: session, confirmed, waitlisted |
| staff_session_cancel | POST `/staff/sessions/<int:pk>/cancel/` | cancel form, expected_revision, reason |
| staff_audit | GET `/staff/audit/` | `staff/audit.html`: events, page_obj |
| login/logout/signup | `/accounts/login/`, `/accounts/logout/`, `/accounts/signup/` | `registration/login.html`, `registration/signup.html` |
| health | GET `/health/` | Returns only the status of the app and the database, no secrets or settings |

Django renders and validates the form fields, and the templates escape input and errors. Do not rebuild `form.quantity`, `form.allow_waitlist`, or the hidden `request_id` and `expected_revision` by hand. When the context changes, update this table.

## Operations

Production runs Gunicorn and MySQL 9.7 behind HTTPS. It refuses debug mode, wildcard hosts, fixed secrets, and a default administrator password. The web database role can only read and write the tables it needs. A separate role runs migrations. The app uses Argon2, limits sign-in attempts, and sets a strict CSP and secure cookies.

A new database has no customers, administrators, or bookings. The operator supplies the secrets and creates the first administrator. The test seed works only in staging and development.

No deployment target is set, so the app has not been published on a real domain. The operator sets up TLS, monitoring, backup retention, and recovery. A backup counts as tested only after it was restored into another database and the booking and audit rules were checked again. The [deployment guide](README.md) has the steps.
