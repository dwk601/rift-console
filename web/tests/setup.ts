declare global {
  var __UI_SDK_STRICT__: boolean | undefined;
}

if (typeof window !== "undefined") {
  globalThis.__UI_SDK_STRICT__ = true;
  HTMLElement.prototype.showPopover = function () { this.setAttribute("data-test-popover-open", ""); };
  HTMLElement.prototype.hidePopover = function () { this.removeAttribute("data-test-popover-open"); };
  document.head.append(Object.assign(document.createElement("style"), {
    textContent: "[popover][data-test-popover-open] { display: block !important; }",
  }));
  Element.prototype.getAnimations = () => [];
  window.scrollTo = function () {};
  Element.prototype.checkVisibility = () => true;
  document.elementFromPoint = () => null;
  document.elementsFromPoint = () => [];
  globalThis.ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  };
}

export {};
