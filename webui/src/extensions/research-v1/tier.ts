// 情報源の格（T1〜T3、渡した資料は 0）の札。調査の拡張だけが使う
import { FILE_HOST } from "../../core/util.ts";

export const tier = (t?: number | null): string => t === 0 ? `<span class="tier">${FILE_HOST}</span>` : t ? `<span class="tier${t === 1 ? " t1" : ""}">T${t}</span>` : "";
