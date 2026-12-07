const screens = [
  {
    page: 7,
    left: "Screen A\n\nBeth learned about the accident from a woman with a clipboard.\n\nThe next day her picture appeared in the newspaper.",
    right: "The house stood at the end of the road.\n\nShe was too young to understand what had happened."
  },
  {
    page: 7,
    left: "Screen B\n\nThe children lined up quietly for their medicine.\n\nBeth watched the older girls carefully.",
    right: "Nobody explained the rules to her.\n\nShe learned by watching what everyone else did."
  },
  {
    page: 8,
    left: "Screen C\n\nThe tallest girl was Jolene. She was twelve.\n\nShe turned and looked down at Beth.",
    right: "Beth could find nothing to say.\n\nShe stood in line, waiting."
  },
  {
    page: 9,
    left: "Screen D\n\nSome children got adopted right off.\n\nBeth wondered if she was a lifer.",
    right: "Jolene was the best player by far.\n\nThe team had always won."
  },
  {
    page: 9,
    left: "Screen E\n\nGym was bad, and volleyball was the worst.\n\nBeth could never hit the ball right.",
    right: "Jolene stopped her after gym.\n\nLet me show you something, she said."
  },
  {
    page: 10,
    left: "Screen F\n\nBeth worked on it over the next week.\n\nIt was not something she feared anymore.",
    right: "Every Tuesday, Miss Graham sent Beth downstairs.\n\nThe basement smelled musty."
  }
];

const shell = document.querySelector("#reader-shell");
const pageOne = document.querySelector("#page-one");
const pageTwo = document.querySelector("#page-two");
const position = document.querySelector("#position");
const progress = document.querySelector("#progress");
let index = 0;
let renderToken = 0;
let previousNoOp = false;
let previousWrongTarget = false;
let secondForwardWrongTarget = false;
let forwardCount = 0;
let previousDelayMs = 0;

function render() {
  const screen = screens[index];
  pageOne.textContent = screen.left;
  pageTwo.textContent = screen.right;
  position.textContent = `Page ${screen.page} of 10`;
  progress.textContent = `${Math.round(index / (screens.length - 1) * 100)}%`;
  document.querySelector("#next").hidden = index === screens.length - 1;
}

function advance(count = 1, delay = 0, blankFirst = false) {
  const token = ++renderToken;
  if (blankFirst) {
    pageOne.textContent = "";
    pageTwo.textContent = "";
  }
  window.setTimeout(() => {
    if (token !== renderToken) return;
    index = Math.min(index + count, screens.length - 1);
    render();
  }, delay);
}


document.querySelector("#next").onclick = () => {
  forwardCount += 1;

  if (secondForwardWrongTarget && forwardCount === 2) {
    advance(2);
    return;
  }

  advance();
};

document.querySelector("#previous").onclick = () => {
  if (previousNoOp) return;

  if (previousWrongTarget) {
    index = Math.min(index + 1, screens.length - 1);
    render();
    return;
  }

  if (previousDelayMs > 0) {
    const token = ++renderToken;

    window.setTimeout(() => {
      if (token !== renderToken) return;

      index = Math.max(index - 1, 0);
      render();
    }, previousDelayMs);

    return;
  }

  index = Math.max(index - 1, 0);
  render();
};

document.querySelector("#toggle-mode").onclick = () => {
  shell.dataset.mode = shell.dataset.mode === "two-column" ? "single-column" : "two-column";
};
document.querySelector("#no-op").onclick = () => {};
document.querySelector("#double-next").onclick = () => advance(2);
document.querySelector("#delayed-next").onclick = () => advance(1, 1500);
document.querySelector("#blank-next").onclick = () => advance(1, 800, true);

document.addEventListener("keydown", (event) => {
  if (event.key === "ArrowRight") advance();
  if (event.key === "ArrowLeft") {
    index = Math.max(index - 1, 0);
    render();
  }
});

window.syntheticReader = {
  getState: () => ({ index, page: screens[index].page, mode: shell.dataset.mode }),
  setIndex: (newIndex) => { index = Math.max(0, Math.min(newIndex, screens.length - 1)); render(); },
  setPreviousNoOp: (enabled) => { previousNoOp = enabled; },
  setPreviousWrongTarget: (enabled) => { previousWrongTarget = enabled; },
  setSecondForwardWrongTarget: (enabled) => {
    secondForwardWrongTarget = enabled;
    forwardCount = 0;
  },
  setPreviousDelay: (delayMs) => {
    previousDelayMs = delayMs;
  },
  advance,
};

render();
