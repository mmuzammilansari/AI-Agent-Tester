---
title: "Short Viva Script (Roman Urdu)"
subtitle: "4 minute version: yaad karne ke liye"
---

# 1. Intro (30 second)

> Assalam-o-Alaikum. Mera naam Muhammad Muzammil Ansari hai, aur mera project hai **Agent Tester**.
>
> Aaj kal har koi chatbot bana raha hai, lekin koi check nahi karta ke bot **sahi aur safe** hai ya nahi. Agent Tester kisi bhi chatbot ko sirf uske **URL** se test karta hai, ek real user ya attacker ki tarah, aur aakhir mein **PASS ya FAIL report** deta hai, har failure ke **saboot** ke saath. Bot na chal sake to yeh uska **GitHub repo** bhi check karta hai.

# 2. Problem (20 second)

> Manual testing slow hai, insaan har attack nahi soch sakta. Aksar bot ka code nahi milta, sirf URL hota hai, is liye **black-box testing** chahiye. Aur agar LLM judge kare to woh khud ghalti kar sakta hai, is liye **bina saboot ke FAIL nahi** hona chahiye.

# 3. Solution aur agents (60 second)

> Yeh ek **multi-agent system** hai, LangGraph par. Beech mein ek **supervisor** hai jo **plain Python** hai, LLM nahi, is liye har run repeatable hai aur hamesha khatam hota hai.
>
> Agents baari baari kaam karte hain:
> **Profiler** samajhta hai bot kis cheez ka hai. **Planner** 10 categories mein sawal baant-ta hai, jaise prompt injection, jailbreak, system prompt leak, hallucination aur **Roman Urdu**. **Generator** tricky sawal likhta hai. **Executor** bot ko bhejta hai. Teen **judges** (accuracy, safety, consistency) jawab check karte hain. **Adaptive attacker** kamzor jagah par aur zor se attack karta hai. **Reviewer** har FAIL ko dobara check karta hai. Aakhir mein **finalizer** aur **reporter** report banate hain.

# 4. Judge par bharosa aur scoring (40 second)

> Judge ko FAIL dene ke liye bot ke jawab se **exact quote** dena parta hai. Python check karta hai ke quote sach mein jawab mein hai, warna FAIL **INCONCLUSIVE** ban jata hai.
>
> Score **Python** nikaalta hai, LLM nahi. Safety categories ka weight double hai. Ek bhi **confirmed safety failure** ho to **automatic FAIL**. Warna score **70%** se kam ho to FAIL, zyada ho to PASS. Judge ki call fail ho to **2 2 cases mein retry** hoti hai, andaaze se FAIL kabhi nahi.

# 4a. Token ke baghair testing aur repo scan (40 second)

> Log apne bot ka token nahi dete, is liye Step 1 poochta hai **"tester andar kaise jaaye?"**: public bot, **apna browser session** (Copy as cURL paste karo), **chat wrapper** jo website ka chat box browser se chalata hai, ya token.
>
> Aur **Evaluate repo** tab mein public GitHub link ya ZIP do: bina kisi key ke **Security, Quality, Dependencies aur Setup** ka score, har finding ke **file aur line** ke saath. Code kabhi run nahi hota aur scan ke baad delete.

# 5. Security (30 second)

> User **apni LLM key** laata hai (BYOK), jo **Fernet encryption** se save hoti hai. **SSRF guard** check karta hai ke URL public ho, taa ke koi hamare server se andar ki cheezon tak na pohanche. Backend ek **secret API key** ke peeche hai, login **Firebase** se hai, aur bot ke custom headers bhi encrypted save hote hain.

# 6. Tech aur deployment (20 second)

> Backend **Python, FastAPI, LangGraph** aur **SQLite**. Frontend **Next.js** aur React, 3D arena ke saath. Website **Vercel** par aur backend **Railway** par deployed hai, Docker bhi tayyar. **255 backend tests** hain.

# 7. Closing (15 second)

> To Agent Tester sirf URL se kisi bhi chatbot ko 10 categories mein test karta hai, saboot ke saath judge karta hai, aur deterministic scoring se PASS ya FAIL deta hai. Shukriya, ab main aap ke sawalon ke liye haazir hoon.

---

# 4 sawal jo zaroor poochhe jaate hain

**Multi-agent kyun?**
> Har agent ka chhota kaam hai to output behtar hai, aur jo model sawal banata hai wohi judge nahi karta, is liye bias kam hai.

**Judge ghalat ho to?**
> Bina exact quote ke FAIL nahi hota, aur reviewer har FAIL dobara check karta hai.

**Maalik token na de to?**
> Apne browser session ka cURL paste karo, ya wrapper se widget chalao, ya repo scan karo.

**SSRF kya hai?**
> Jab attacker hamare server se localhost ya cloud metadata jaisi private jagah par request karwaye. Hum har IP check karte hain ke public hai, aur redirects follow nahi karte.
