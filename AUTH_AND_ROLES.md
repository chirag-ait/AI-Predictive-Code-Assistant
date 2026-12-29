# Login, Registration and Roles

- The first account registered when no administrator exists becomes the **Admin**.
- All later accounts are registered as **Developers**.
- Developers can use the normal workspace but do not see Dataset Manager.
- Dataset Manager API endpoints require a valid admin session; hiding the menu is not the only protection.
- Passwords are stored as PBKDF2-HMAC-SHA256 hashes with unique salts. Session tokens are stored hashed and expire after seven days.
- Sign out removes the browser token and invalidates the backend session.

## Existing database
The backend adds a `role` column to an existing `users` table automatically. If the existing database has no admin, the next successful registration becomes the admin.

## Important deployment note
This is a local/demo role setup. For a public production deployment, use controlled admin provisioning, HTTPS, rate limiting, CSRF protections where applicable, and a managed identity/session solution. The first-admin bootstrap should be disabled after initial setup.
