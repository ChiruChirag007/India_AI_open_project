# Hinglish and voice input

Genie uses Gemini to interpret free-text English, Hindi and Hinglish requests.
Groq remains the main agent for complex requests. Simple searches use the
catalog directly. The interpreter returns structured constraints and a faithful
English rendering. The commerce service still checks profile restrictions and
cart eligibility in code.

## Setup

Set these values in your local environment file. Keep keys out of Git.

```dotenv
GEMINI_API_KEY=your_gemini_api_key
GEMINI_LANGUAGE_MODEL=gemini-3.5-flash-lite
GROQ_API_KEY=your_groq_api_key
```

Run from the repository root in separate terminals.

```powershell
uv sync
uv run --directory apps/backend uvicorn app.main:app --reload
```

```powershell
Set-Location apps/web
npm run dev
```

## Try it

- Type `Mujhe ₹300 ke andar teekha chicken chahiye, peanut nahi hona chahiye`.
- Select Hindi / Hinglish and Dictate message. Allow microphone access, review
  the editable transcript, then send it. Choose English (India) for English.
- Review the cart and use the confirmation control or send an explicit
  confirmation such as `kar do`. A total above ₹2,000 requires a second
  confirmation. Dictation alone and model translations never authorize checkout.

Browser speech recognition support varies. Use localhost or HTTPS and allow
microphone access. The browser may send audio to its speech service. The app
sends the reviewed text to Gemini for interpretation and may send the text to
Groq for complex requests. It does not upload audio to the backend.

Gemini calls add latency and cost and can hit quota limits. If interpretation
fails, Genie asks the user to retry or check configuration. Explicit app
controls remain available. For evaluation cost estimates, add the actual
Gemini model's input, cached input and output rates to your pricing file.
Model interpretation can be imperfect. Verify allergies in the profile and
confirm ingredients with the restaurant when needed.

Offline checks

```powershell
uv run --directory apps/backend pytest -q
```

## Live verification

From the repository root, run the optional language checks. The live command
sends up to four requests to Gemini and may incur cost. It does not touch the
database or place orders.

```powershell
uv run --directory apps/backend python ../../scripts/smoke_language.py
uv run --directory apps/backend python ../../scripts/smoke_language.py --live
```

Expect four PASS lines. REVIEW means the model returned an unexpected
interpretation. An ERROR usually means configuration, access, or quota needs
checking. Check the provider dashboard for details without sharing your key.

Start the backend and frontend as shown above. Sign in with a test account
and set a city, diet, budget and allergens in the profile. In chat, try
`Mujhe ₹300 ke andar teekha chicken chahiye, peanut nahi hona chahiye`
with a non-vegetarian profile. Check the displayed prices and allergens.
Use Dictate message, allow microphone access, edit the transcript and send it.
Check that dictation alone never sends a message or places an order.

Add a permitted dish, review the order, then say `Order mat karo`. Verify
the cart remains and no order is created. Review again and explicitly confirm
only if you intend to create a simulated order. For totals above ₹2,000,
verify the second confirmation appears before placement.
