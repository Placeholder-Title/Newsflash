(() => {
  "use strict";
  if (window.NEWSFLASH_DOPAMINE_ENABLED === false) return;
  const XP_KEY = "newsflash_dopamine_last_xp_v1", LEVEL_KEY = "newsflash_dopamine_last_level_v1", ARTICLE_KEY = "newsflash_dopamine_last_articles_v1", SESSION_KEY = "newsflash_dopamine_session_reads_v1", COSMETIC_KEY = "newsflash_dopamine_cosmetics_v1";
  let refreshPromise = null;
  const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  function layer() { let el=document.getElementById("dopamine-layer"); if(!el){el=document.createElement("div");el.id="dopamine-layer";el.setAttribute("aria-live","polite");document.body.appendChild(el);} return el; }
  function confetti(parent,n,intense) {
    const colors=["#f28b45","#f5cbd5","#c9e2fa","#cce8ce","#f8e4a8","#b9a7e8"];
    for(let i=0;i<n;i++){const p=document.createElement("i");p.className="dopamine-confetti";p.style.setProperty("--dx",((Math.random()-.5)*(intense?520:300))+"px");p.style.setProperty("--dy",(Math.random()*(intense?360:230)+80)+"px");p.style.setProperty("--rot",(Math.random()*900-450)+"deg");p.style.setProperty("--delay",(Math.random()*220)+"ms");p.style.setProperty("--piece-color",colors[i%colors.length]);parent.appendChild(p);}
  }
  function toast(message,kind,duration) {
    const el=document.createElement("div");el.className="dopamine-toast dopamine-toast-"+(kind||"xp");el.textContent=message;layer().appendChild(el);setTimeout(()=>el.remove(),duration||1900);
  }
  function levelUp(level,title) {
    const root=layer();if(root.querySelector(".dopamine-level-overlay"))return;
    const overlay=document.createElement("div");overlay.className="dopamine-level-overlay";
    overlay.innerHTML='<section class="dopamine-level-card" role="dialog" aria-modal="true" aria-label="Level up"><p class="dopamine-level-kicker">NEWSFLASH PROGRESSION</p><div class="dopamine-level-number">LEVEL '+Number(level)+'</div><h2>YOU LEVELLED UP!</h2><p class="dopamine-level-title">'+esc(title||"A new chapter awaits.")+'</p><p class="dopamine-level-copy">Your curiosity is paying off.</p><button type="button" class="dopamine-level-close">LET’S GO!</button></section>';
    root.appendChild(overlay);confetti(overlay.querySelector(".dopamine-level-card"),65,true);
    const close=()=>overlay.remove();overlay.querySelector("button").addEventListener("click",close);overlay.addEventListener("click",e=>{if(e.target===overlay)close();});setTimeout(close,8500);
  }
  function sessionMilestone(count) {
    const old=Number(sessionStorage.getItem(SESSION_KEY)||0), next=Math.max(old,count);sessionStorage.setItem(SESSION_KEY,String(next));
    [[1,"FIRST ARTICLE! You’re off."],[3,"THREE-ARTICLE COMBO!"],[5,"FIVE ARTICLES. ABSOLUTE MACHINE."]].forEach(([n,msg])=>{if(old<n&&next>=n)toast(msg,"milestone",2600);});
  }
  function articleMilestone(count,previous) {
    const messages={50:"50 ARTICLES READ. You’re building quite the archive.",100:"100 ARTICLES! WORLD WATCHER ENERGY.",250:"250 ARTICLES. NEWSFLASH LEGEND MATERIAL."};
    if(messages[count]&&previous<count)toast(messages[count],"milestone",3200);
  }
  function progressEffects() {
    document.querySelectorAll(".xp-progress-fill,.xp-progress-bar-fill,#xp-progress-fill").forEach(el=>{el.classList.remove("dopamine-progress-pulse");void el.offsetWidth;el.classList.add("dopamine-progress-pulse");});
    document.querySelectorAll(".article-card.article-is-read").forEach(card=>{if(card.dataset.dopamineRead==="1")return;card.dataset.dopamineRead="1";card.classList.add("dopamine-article-read");});
  }
  function animateXP(value) {
    const el=document.getElementById("xp-total");if(!el)return;
    const start=Number(el.textContent.replace(/,/g,""))||0,end=Number(value)||0;if(start===end)return;
    const began=performance.now(),duration=650;
    const tick=now=>{const t=Math.min(1,(now-began)/duration),eased=1-Math.pow(1-t,3);el.textContent=Math.round(start+(end-start)*eased).toLocaleString();if(t<1)requestAnimationFrame(tick);};
    requestAnimationFrame(tick);
  }
  async function refresh() {
    if(refreshPromise)return refreshPromise;
    refreshPromise=(async()=>{try{
      const r=await fetch("/api/me/stats",{credentials:"same-origin",cache:"no-store"});if(!r.ok)return;const d=await r.json();
      const xp=Number(d.xp||0),level=Number(d.level||1),articles=Number(d.articles_read||0),oldXP=localStorage.getItem(XP_KEY),oldLevel=Number(localStorage.getItem(LEVEL_KEY)||1),oldArticles=Number(localStorage.getItem(ARTICLE_KEY)||articles);
      if(oldXP!==null){if(xp>Number(oldXP)){if(level>oldLevel)levelUp(level,d.level_title);else if(!document.querySelector(".article-xp-toast"))toast("+"+(xp-Number(oldXP))+" XP","xp");progressEffects();animateXP(xp);}
        if(articles>oldArticles){sessionMilestone(Number(sessionStorage.getItem(SESSION_KEY)||0)+(articles-oldArticles));articleMilestone(articles,oldArticles);}}
      const cosmetics=d.cosmetic_unlocks||[],oldCosmetics=JSON.parse(localStorage.getItem(COSMETIC_KEY)||"null");
      if(oldCosmetics!==null)cosmetics.filter(id=>!oldCosmetics.includes(id)).forEach((id,index)=>setTimeout(()=>toast("NEW NAMEPLATE UNLOCKED!","milestone",3000),index*700));
      localStorage.setItem(COSMETIC_KEY,JSON.stringify(cosmetics));
      localStorage.setItem(XP_KEY,String(xp));localStorage.setItem(LEVEL_KEY,String(level));localStorage.setItem(ARTICLE_KEY,String(articles));
    }catch(e){console.debug("NEWSFLASH dopamine effects unavailable:",e);}finally{refreshPromise=null;}})();
    return refreshPromise;
  }
  function quizResult(result) {
    const score=Number(result&&result.score||0),total=Number(result&&result.total||3),content=document.getElementById("quiz-content");if(!content)return;
    let heading,copy,cls,burst;
    if(score===0){heading="WELL... THAT HAPPENED.";copy="A tiny tumbleweed moment. At least the explanations are here now.";cls="quiz-zero";burst=0;}
    else if(score/total<.5){heading="A LITTLE SOMETHING!";copy="One right answer. That’s one more fact in the brain.";cls="quiz-one";burst=8;}
    else if(score<total){heading="NOW WE’RE TALKING!";copy="Two out of three. The newsroom is impressed.";cls="quiz-two";burst=22;}
    else{heading="PERFECT SCORE!!!";copy="Every answer nailed. RELEASE THE CONFETTI.";cls="quiz-perfect";burst=58;}
    const panel=document.createElement("div");panel.className="dopamine-quiz-celebration "+cls;
    panel.innerHTML='<div class="dopamine-quiz-score">'+score+'/'+total+'</div><h3>'+heading+'</h3><p>'+copy+'</p>';content.prepend(panel);if(burst)confetti(panel,burst,score===total);
    if(score===total){panel.classList.add("dopamine-screen-pop");toast("QUIZ PERFECTED!","milestone",2400);}
    refresh();
  }
  async function checkAchievements() {
    try {
      const r=await fetch("/api/me/achievement-unlocks",{credentials:"same-origin",cache:"no-store"});
      if(!r.ok)return;
      const data=await r.json(), items=data.unlocks||[];
      const ids=items.map(x=>x.id), prior=JSON.parse(localStorage.getItem("newsflash_dopamine_achievements_v1")||"null");
      if(prior===null){localStorage.setItem("newsflash_dopamine_achievements_v1",JSON.stringify(ids));return;}
      const fresh=items.filter(x=>!prior.includes(x.id));
      fresh.forEach((item,index)=>setTimeout(()=>{toast("ACHIEVEMENT UNLOCKED: "+item.name,"milestone",3400);const root=layer();const spark=document.createElement("span");spark.className="dopamine-achievement-spark";spark.textContent="✦";root.appendChild(spark);setTimeout(()=>spark.remove(),1200);},index*900));
      localStorage.setItem("newsflash_dopamine_achievements_v1",JSON.stringify(ids));
    }catch(e){console.debug("Achievement celebration unavailable:",e);}
  }
  function showLuckyCookie() {
    const part=document.cookie.split(";").map(x=>x.trim()).find(x=>x.startsWith("newsflash_lucky_xp="));
    if(!part)return;
    document.cookie="newsflash_lucky_xp=; Max-Age=0; path=/; SameSite=Lax";
    const amount=Number(part.split("=")[1]||5);
    toast("LUCKY FIND! +"+amount+" BONUS XP","milestone",3000);
  }
  window.NewsflashDopamine={refresh:refresh,quizResult:quizResult,xpChanged:refresh};
  window.addEventListener("newsflash:quiz-complete",e=>quizResult(e.detail));
  window.addEventListener("newsflash:xp-change",()=>{refresh();checkAchievements();});
  window.addEventListener("newsflash:quiz-complete",checkAchievements);
  window.addEventListener("focus",()=>{refresh();checkAchievements();showLuckyCookie();});
  window.addEventListener("pageshow",()=>{refresh();progressEffects();checkAchievements();showLuckyCookie();});
  const observer=new MutationObserver(()=>document.querySelectorAll(".article-xp-toast").forEach(el=>el.classList.add("dopamine-xp-pop")));
  observer.observe(document.documentElement,{childList:true,subtree:true});
  const quizContent=document.getElementById("quiz-content");
  if(quizContent){
    quizContent.addEventListener("change",event=>{
      if(!event.target.matches(".quiz-option input[type=radio]"))return;
      const label=event.target.closest(".quiz-option");if(!label)return;
      label.classList.remove("dopamine-answer-selected");void label.offsetWidth;label.classList.add("dopamine-answer-selected");
    });
    const quizObserver=new MutationObserver(()=>{
      const result=quizContent.querySelector(".quiz-result");
      if(!result){quizContent.dataset.dopamineCelebrated="0";return;}
      if(quizContent.dataset.dopamineCelebrated==="1"||quizContent.textContent.includes("You already completed this quiz."))return;
      const match=result.textContent.match(/(\d+)\s*\/\s*(\d+)/);
      if(!match)return;
      quizContent.dataset.dopamineCelebrated="1";
      quizResult({score:Number(match[1]),total:Number(match[2])});
      checkAchievements();
    });
    quizObserver.observe(quizContent,{childList:true,subtree:true});
  }
  window.addEventListener("focus",showLuckyCookie);
  window.addEventListener("pageshow",showLuckyCookie);
  refresh();progressEffects();checkAchievements();showLuckyCookie();
})();