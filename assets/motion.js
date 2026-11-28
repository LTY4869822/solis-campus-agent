"use strict";

// Keep movement tied to a real navigation, selection or server-confirmed change.
const FieldMotion = (() => {
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");
  const finePointer = window.matchMedia("(hover: hover) and (pointer: fine)");
  const easing = "cubic-bezier(.2,.78,.18,1)";
  const active = new Set();

  function play(element, frames, duration, delay = 0) {
    if (!element?.animate || reduced.matches || document.hidden) return null;
    const animation = element.animate(frames, {
      duration,
      delay,
      easing,
      fill: "backwards",
    });
    active.add(animation);
    const release = () => active.delete(animation);
    animation.addEventListener("finish", release, { once: true });
    animation.addEventListener("cancel", release, { once: true });
    return animation;
  }

  function reveal(element, delay = 0, distance = 9) {
    if (!element) return;
    play(
      element,
      [
        { opacity: 0.35, transform: `translateY(${distance}px)` },
        { opacity: 1, transform: "translateY(0)" },
      ],
      245,
      delay,
    );
  }

  function revealGroup(elements) {
    elements.forEach((element, i) => reveal(element, Math.min(i, 4) * 25));
  }

  function enterPage(main) {
    revealGroup([...main.children].slice(0, 4));
    const hero = main.querySelector(".hero");
    if (hero && !reduced.matches) hero.dataset.reveal = "";
  }

  function selectNav(nav, page) {
    const next = nav.querySelector(`[href="#${CSS.escape(page)}"]`);
    if (!next) return;
    const current = nav.querySelector("[aria-current]");
    if (current !== next) {
      current?.removeAttribute("aria-current");
      current?.classList.remove("active");
      next.classList.add("active");
      next.setAttribute("aria-current", "page");
    }
    nav.style.setProperty("--nav-y", next.offsetTop + "px");
    nav.style.setProperty("--nav-h", next.offsetHeight + "px");
    nav.classList.add("track-ready");
  }

  function focusedControl(root) {
    const el = document.activeElement;
    if (!root?.contains(el)) return "";
    if (el.id) return "#" + CSS.escape(el.id);
    if (el.hasAttribute("data-task"))
      return `[data-task="${CSS.escape(el.dataset.task)}"]`;
    if (!el.dataset.action) return "";
    const id = el.hasAttribute("data-id")
      ? `[data-id="${CSS.escape(el.dataset.id)}"]`
      : "";
    return `[data-action="${CSS.escape(el.dataset.action)}"]${id}`;
  }
  function restoreControl(root, selector) {
    if (selector) root.querySelector(selector)?.focus({ preventScroll: true });
  }

  function swapSlide(hero, outgoing, direction) {
    if (reduced.matches || document.hidden) return;
    hero.dataset.reveal = "";
    const scene = hero.querySelector(".hero-scene");
    const art = scene.querySelector(".hero-art");
    outgoing.classList.add("outgoing");
    scene.append(outgoing);
    const exit = play(
      outgoing,
      [
        { opacity: 1, transform: "scale(1.015)" },
        {
          opacity: 0,
          transform: `translateX(${-direction * 12}px) scale(1.025)`,
        },
      ],
      310,
    );
    if (exit) {
      exit.finished.then(
        () => outgoing.remove(),
        () => outgoing.remove(),
      );
    } else outgoing.remove();
    play(
      art,
      [
        { transform: `translateX(${direction * 10}px) scale(1.035)` },
        { transform: "none" },
      ],
      480,
    );
    reveal(hero.querySelector(".hero-body"), 0, 6);
  }

  function chatSnapshot(chat) {
    if (!chat) return null;
    return {
      count: chat.querySelectorAll(".message").length,
      top: chat.scrollTop,
      atBottom: chat.scrollHeight - chat.scrollTop - chat.clientHeight < 32,
    };
  }
  function restoreChat(chat, previous) {
    if (!chat) return;
    if (!previous || previous.atBottom) chat.scrollTop = chat.scrollHeight;
    else chat.scrollTop = previous.top;
    if (!previous || !previous.atBottom || reduced.matches) return;
    const messages = chat.querySelectorAll(".message");
    for (
      let i = Math.max(previous.count, messages.length - 3);
      i < messages.length;
      i++
    )
      reveal(messages[i], 0, 6);
  }

  function studioSnapshot(main) {
    const tasks = new Map();
    if (!reduced.matches) {
      for (const note of main.querySelectorAll(".task-note")) {
        const key = note.querySelector("[data-task]").dataset.task;
        tasks.set(key, {
          lane: note.closest(".lane").className,
          box: note.getBoundingClientRect(),
        });
      }
    }
    return {
      room: main.dataset.room,
      tasks,
      chat: chatSnapshot(main.querySelector(".chat-list")),
    };
  }
  function restoreStudio(main, previous, room) {
    main.dataset.room = room || "";
    const sameRoom = room && previous?.room === room;
    restoreChat(
      main.querySelector(".chat-list"),
      sameRoom ? previous.chat : null,
    );
    if (!sameRoom || !previous.tasks.size || reduced.matches) return;
    for (const note of main.querySelectorAll(".task-note")) {
      const old = previous.tasks.get(
        note.querySelector("[data-task]").dataset.task,
      );
      if (!old) {
        reveal(note);
        continue;
      }
      if (old.lane === note.closest(".lane").className) continue;
      const box = note.getBoundingClientRect();
      if (box.bottom < 0 || box.top > window.innerHeight) continue;
      const dx = old.box.left - box.left,
        dy = old.box.top - box.top;
      if (Math.abs(dy) > window.innerHeight / 2) {
        reveal(note);
        continue;
      }
      play(
        note,
        [
          { transform: `translate(${dx}px,${dy}px) scale(.98)`, opacity: 0.72 },
          { transform: "none", opacity: 1 },
        ],
        330,
      );
    }
  }

  // One composited highlight, with at most one geometry read per input frame.
  let tracked = null,
    frame = 0,
    x = 0,
    y = 0;
  function releaseLight() {
    cancelAnimationFrame(frame);
    frame = 0;
    if (!tracked) return;
    tracked.classList.remove("has-light");
    ["--art-x", "--art-y", "--light-x", "--light-y"].forEach((k) =>
      tracked.style.removeProperty(k),
    );
    tracked = null;
  }
  function drawLight() {
    frame = 0;
    if (!tracked?.isConnected || document.hidden || reduced.matches) {
      releaseLight();
      return;
    }
    const rect = tracked.getBoundingClientRect();
    const px = x - rect.left,
      py = y - rect.top;
    tracked.style.setProperty(
      "--art-x",
      ((px / rect.width - 0.5) * 8).toFixed(2) + "px",
    );
    tracked.style.setProperty(
      "--art-y",
      ((py / rect.height - 0.5) * 6).toFixed(2) + "px",
    );
    tracked.style.setProperty("--light-x", px + "px");
    tracked.style.setProperty("--light-y", py + "px");
    tracked.classList.add("has-light");
  }
  document.addEventListener(
    "pointermove",
    (event) => {
      if (
        !finePointer.matches ||
        reduced.matches ||
        event.pointerType === "touch"
      )
        return;
      const hero = event.target.closest?.(".hero");
      if (tracked !== hero) {
        releaseLight();
        tracked = hero;
      }
      if (!hero) return;
      x = event.clientX;
      y = event.clientY;
      if (!frame) frame = requestAnimationFrame(drawLight);
    },
    { passive: true },
  );
  document.addEventListener("pointerout", (event) => {
    if (tracked && !tracked.contains(event.relatedTarget)) releaseLight();
  });
  window.addEventListener("scroll", releaseLight, { passive: true });
  function stopMotion() {
    releaseLight();
    for (const animation of active) animation.cancel();
  }
  reduced.addEventListener("change", () => {
    if (reduced.matches) stopMotion();
  });
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) stopMotion();
  });
  window.addEventListener("resize", () => {
    const nav = document.querySelector("#nav");
    const current = nav?.querySelector("[aria-current]");
    if (current) selectNav(nav, current.hash.slice(1));
  });
  return {
    enterPage,
    selectNav,
    reveal,
    revealGroup,
    focusedControl,
    restoreControl,
    swapSlide,
    studioSnapshot,
    restoreStudio,
    chatSnapshot,
    restoreChat,
  };
})();
