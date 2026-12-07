import { useEffect } from "react";
import { youtubeThumb } from "./format";

const LOGO = "/yobot.png";
const SIZE = 64;
const icons = new Map<string, string | null>();  // thumbnail URL → square icon (data URL), or null if it failed

function iconLink(): HTMLLinkElement {
  let link = document.querySelector<HTMLLinkElement>('link[rel="icon"]');
  if (!link) {
    link = document.createElement("link");
    link.rel = "icon";
    document.head.appendChild(link);
  }
  return link;
}

function setIcon(href: string) {
  const link = iconLink();
  if (link.getAttribute("href") === href) return;
  link.type = "image/png";
  link.href = href;
}

/** A square, rounded icon cut from the middle of a (16:9) thumbnail; null if it can't be loaded or read. */
function squareIcon(src: string): Promise<string | null> {
  if (icons.has(src)) return Promise.resolve(icons.get(src)!);
  return new Promise((resolve) => {
    const done = (icon: string | null) => {
      icons.set(src, icon);
      resolve(icon);
    };
    const img = new Image();
    img.crossOrigin = "anonymous";  // YouTube's thumbnails allow it, so the canvas stays readable
    img.onload = () => {
      try {
        const side = Math.min(img.naturalWidth, img.naturalHeight);
        const canvas = document.createElement("canvas");
        canvas.width = canvas.height = SIZE;
        const ctx = canvas.getContext("2d")!;
        ctx.beginPath();
        ctx.roundRect(0, 0, SIZE, SIZE, SIZE / 5);
        ctx.clip();
        ctx.drawImage(img, (img.naturalWidth - side) / 2, (img.naturalHeight - side) / 2, side, side, 0, 0, SIZE, SIZE);
        done(canvas.toDataURL("image/png"));
      } catch {
        done(null);  // a host without CORS taints the canvas
      }
    };
    img.onerror = () => done(null);
    img.src = src;
  });
}

/** The browser tab's icon: the playing song's thumbnail, or the YoBot logo when nothing plays. */
export function useTabIcon(songUrl: string | null | undefined, thumbnail: string | null | undefined) {
  const src = youtubeThumb(songUrl) ?? thumbnail ?? null;
  useEffect(() => {
    if (!src) {
      setIcon(LOGO);
      return;
    }
    let current = true;
    squareIcon(src).then((icon) => { if (current) setIcon(icon ?? LOGO); });
    return () => { current = false; };
  }, [src]);
  useEffect(() => () => setIcon(LOGO), []);  // signed out: back to the logo
}
