# AgriLink AI product requirements

## Account and history

- A user can create accounts with different email addresses and sign in again after logout.
- Each account's crop scans, orders, profile, and related history remain associated with that account and are not shown to another account.
- History is stored server-side. Production hosting must use a persistent database volume or managed database; GitHub Pages alone cannot run the Flask API or store private user data.
- The interface provides an "Add another account" path that signs out the current session and opens account creation or account switching without deleting the current account.

## Languages

- The interface offers English, Amharic, Afaan Oromo, Tigrinya, Somali, and Arabic.
- The selected language is stored on the account and passed to the AI Assistant and Crop Doctor prompts.
- Translation coverage prioritizes authentication, navigation, Crop Doctor, AI Assistant, premium, and account-switching controls.

## AI response readability

- Crop Doctor and AI Assistant responses provide selectable Default, Readable, Serif, and Mono font styles.
- Font preferences are stored locally per browser feature and do not change the AI output itself.

## Premium

- Premium has a visible workspace page and a real Chapa checkout path when `CHAPA_SECRET_KEY` is configured.
- A subscription becomes active only after Chapa verification; unavailable payment configuration must remain clearly unavailable.
- Active Premium accounts can download a CSV export of their full crop-diagnosis and marketplace-order history.
