---
name: "Bug"
about: "Something does not work as it should"
labels: ["type:bug", "status:refine"]
---

<!-- pacenotes:template bug -->
<!-- pacenotes:lang en -->

<!-- pacenotes:section brief -->
### 🗣️ In short

<!-- In 1 or 2 sentences, without jargon, as you would tell support or sales: what does not work, for whom, and what is expected instead. -->

---

<!-- pacenotes:section context -->
### 🧩 Context

<!-- Where the bug was met: which page, action, API, environment. -->

---

<!-- pacenotes:section diagnosis -->
### 📸 Diagnosis (logs, screenshots, video)

<!-- Anything that helps understand the bug: screenshots, error logs, a video of it happening. -->

---

<!-- pacenotes:section steps -->
### 🔁 Steps to reproduce

<!-- The exact steps, numbered: 1. Go to… 2. Click… 3. See… A defect found by a review, an audit or reading the code and never reproduced: write “Not reproduced — found by <review / audit>” and describe the faulty execution path under Diagnosis. It is still a bug. -->

---

<!-- pacenotes:section expected -->
### ✅ Expected result

<!-- The behaviour expected. -->

---

<!-- pacenotes:section actual -->
### ❌ Actual result

<!-- The behaviour today, and why it is wrong. Not reproduced: the faulty behaviour as the code implies it, what will happen once the path is taken. -->

---

<!-- pacenotes:section acceptance -->
### ✅ Acceptance criteria

<!-- One checkable statement per criterion, numbered AC-1, AC-2…, as When / Then, proving the fix: at least a regression test that fails before the fix and passes after. Mark “(after deployment)” a criterion only checkable once deployed, with the environment, the delay and the measure. -->

---

<!-- pacenotes:section technical -->
### 🔧 Technical information

<!-- Fill in what applies. -->

- **Detection:** <!-- seen in production / found by a review or an audit, not reproduced -->
- **Environment:** <!-- production / staging / local -->
- **Browser / OS / device:** <!-- if relevant -->
- **App version:** <!-- if applicable -->
- **URL or endpoint:** <!-- for an API -->

---
