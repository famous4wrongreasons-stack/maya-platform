/* qrcode.js — Автономный генератор сканируемых QR-кодов (ISO/IEC 18004, Byte mode, ECC-M)
 * Без внешних CDN. Рендерит чёткий SVG для экрана установки и главной страницы.
 */
(function (global) {
  'use strict';

  // GF(256) таблицы с примитивным полиномом 0x11d
  const EXP = new Uint8Array(512);
  const LOG = new Uint8Array(256);
  (function initGF() {
    let x = 1;
    for (let i = 0; i < 255; i++) {
      EXP[i] = x;
      LOG[x] = i;
      x <<= 1;
      if (x & 0x100) x ^= 0x11d;
    }
    for (let i = 255; i < 512; i++) EXP[i] = EXP[i - 255];
  })();

  function gfMul(a, b) {
    return a === 0 || b === 0 ? 0 : EXP[LOG[a] + LOG[b]];
  }

  function rsGeneratorPoly(degree) {
    let poly = new Uint8Array([1]);
    for (let i = 0; i < degree; i++) {
      const next = new Uint8Array(poly.length + 1);
      const factor = EXP[i];
      for (let j = 0; j < poly.length; j++) {
        next[j] ^= poly[j];
        next[j + 1] ^= gfMul(poly[j], factor);
      }
      poly = next;
    }
    return poly;
  }

  function rsRemainder(data, ecLen) {
    const gen = rsGeneratorPoly(ecLen);
    const rem = new Uint8Array(ecLen);
    for (let i = 0; i < data.length; i++) {
      const factor = data[i] ^ rem[0];
      rem.copyWithin(0, 1);
      rem[ecLen - 1] = 0;
      if (factor !== 0) {
        for (let j = 0; j < ecLen; j++) {
          rem[j] ^= gfMul(gen[j + 1], factor);
        }
      }
    }
    return rem;
  }

  // Параметры версий 1..8 для уровня коррекции M: [totalCodewords, ecCodewordsPerBlock, numBlocksGroup1, dataPerBlockG1, numBlocksGroup2, dataPerBlockG2, alignCoords]
  const VERSIONS_M = {
    1: { total: 26, ec: 10, g1: 1, d1: 16, g2: 0, d2: 0, align: [] },
    2: { total: 44, ec: 16, g1: 1, d1: 28, g2: 0, d2: 0, align: [6, 18] },
    3: { total: 70, ec: 26, g1: 1, d1: 44, g2: 0, d2: 0, align: [6, 22] },
    4: { total: 100, ec: 18, g1: 2, d1: 32, g2: 0, d2: 0, align: [6, 26] },
    5: { total: 134, ec: 24, g1: 2, d1: 43, g2: 0, d2: 0, align: [6, 30] },
    6: { total: 172, ec: 16, g1: 4, d1: 27, g2: 0, d2: 0, align: [6, 34] },
    7: { total: 196, ec: 18, g1: 4, d1: 31, g2: 0, d2: 0, align: [6, 22, 38] },
    8: { total: 242, ec: 22, g1: 2, d1: 38, g2: 2, d2: 39, align: [6, 24, 42] },
  };

  function encodeUTF8(str) {
    return new TextEncoder().encode(String(str));
  }

  function pickVersion(byteLen) {
    for (let v = 1; v <= 8; v++) {
      const cfg = VERSIONS_M[v];
      const cap = cfg.g1 * cfg.d1 + cfg.g2 * cfg.d2;
      // 4 бита mode (0100) + 8 бит длины + 8*byteLen <= cap*8
      if (byteLen + 2 <= cap) return v;
    }
    throw new Error('QR payload too long');
  }

  function buildCodewords(bytes, version) {
    const cfg = VERSIONS_M[version];
    const dataCap = cfg.g1 * cfg.d1 + cfg.g2 * cfg.d2;
    const bits = [];
    const pushBits = (val, len) => {
      for (let i = len - 1; i >= 0; i--) bits.push((val >>> i) & 1);
    };

    pushBits(0b0100, 4); // Byte mode
    pushBits(bytes.length, 8); // Ver 1..9: 8-bit character count
    for (let i = 0; i < bytes.length; i++) pushBits(bytes[i], 8);

    const maxBits = dataCap * 8;
    const term = Math.min(4, maxBits - bits.length);
    pushBits(0, term);
    while (bits.length % 8 !== 0) bits.push(0);

    const dataBytes = new Uint8Array(dataCap);
    const byteCount = bits.length / 8;
    for (let i = 0; i < byteCount; i++) {
      let b = 0;
      for (let k = 0; k < 8; k++) b = (b << 1) | bits[i * 8 + k];
      dataBytes[i] = b;
    }
    const pads = [0xec, 0x11];
    for (let i = byteCount; i < dataCap; i++) {
      dataBytes[i] = pads[(i - byteCount) & 1];
    }

    // Разбиваем на блоки и вычисляем Reed-Solomon
    const dataBlocks = [];
    const ecBlocks = [];
    let offset = 0;
    for (let b = 0; b < cfg.g1; b++) {
      const blk = dataBytes.slice(offset, offset + cfg.d1);
      offset += cfg.d1;
      dataBlocks.push(blk);
      ecBlocks.push(rsRemainder(blk, cfg.ec));
    }
    for (let b = 0; b < cfg.g2; b++) {
      const blk = dataBytes.slice(offset, offset + cfg.d2);
      offset += cfg.d2;
      dataBlocks.push(blk);
      ecBlocks.push(rsRemainder(blk, cfg.ec));
    }

    const out = [];
    const maxDataLen = Math.max(cfg.d1, cfg.d2);
    for (let i = 0; i < maxDataLen; i++) {
      for (let b = 0; b < dataBlocks.length; b++) {
        if (i < dataBlocks[b].length) out.push(dataBlocks[b][i]);
      }
    }
    for (let i = 0; i < cfg.ec; i++) {
      for (let b = 0; b < ecBlocks.length; b++) {
        out.push(ecBlocks[b][i]);
      }
    }
    return out;
  }

  function formatBitsECC_M(mask) {
    // ECC level M = 00
    const data = (0b00 << 3) | mask;
    let rem = data << 10;
    for (let i = 14; i >= 10; i--) {
      if ((rem >>> i) & 1) rem ^= 0x537 << (i - 10);
    }
    return ((data << 10) | rem) ^ 0x5412;
  }

  function versionBits(version) {
    let rem = version << 12;
    for (let i = 17; i >= 12; i--) {
      if ((rem >>> i) & 1) rem ^= 0x1f25 << (i - 12);
    }
    return (version << 12) | rem;
  }

  function createMatrix(text) {
    const bytes = encodeUTF8(text);
    const version = pickVersion(bytes.length);
    const size = version * 4 + 17;
    const modules = Array.from({ length: size }, () => new Uint8Array(size));
    const isFunc = Array.from({ length: size }, () => new Uint8Array(size));

    const setFunc = (r, c, dark) => {
      if (r < 0 || c < 0 || r >= size || c >= size) return;
      modules[r][c] = dark ? 1 : 0;
      isFunc[r][c] = 1;
    };

    const drawFinder = (top, left) => {
      for (let dr = -1; dr <= 7; dr++) {
        for (let dc = -1; dc <= 7; dc++) {
          const r = top + dr;
          const c = left + dc;
          if (r < 0 || c < 0 || r >= size || c >= size) continue;
          const onOuter = dr >= 0 && dr <= 6 && dc >= 0 && dc <= 6 && (dr === 0 || dr === 6 || dc === 0 || dc === 6);
          const onInner = dr >= 2 && dr <= 4 && dc >= 2 && dc <= 4;
          setFunc(r, c, onOuter || onInner);
        }
      }
    };

    drawFinder(0, 0);
    drawFinder(0, size - 7);
    drawFinder(size - 7, 0);

    for (let i = 8; i < size - 8; i++) {
      setFunc(6, i, i % 2 === 0);
      setFunc(i, 6, i % 2 === 0);
    }

    const align = VERSIONS_M[version].align;
    for (let i = 0; i < align.length; i++) {
      for (let j = 0; j < align.length; j++) {
        if ((i === 0 && j === 0) || (i === 0 && j === align.length - 1) || (i === align.length - 1 && j === 0)) {
          continue;
        }
        const cr = align[i];
        const cc = align[j];
        for (let dr = -2; dr <= 2; dr++) {
          for (let dc = -2; dc <= 2; dc++) {
            const dist = Math.max(Math.abs(dr), Math.abs(dc));
            setFunc(cr + dr, cc + dc, dist !== 1);
          }
        }
      }
    }

    // Резервируем биты формата + dark module
    for (let i = 0; i <= 8; i++) {
      if (i !== 6) {
        setFunc(8, i, false);
        setFunc(i, 8, false);
      }
    }
    for (let i = 0; i < 8; i++) {
      setFunc(8, size - 1 - i, false);
    }
    for (let i = 0; i < 7; i++) {
      setFunc(size - 1 - i, 8, false);
    }
    setFunc(size - 8, 8, true);

    if (version >= 7) {
      const vbits = versionBits(version);
      for (let i = 0; i < 18; i++) {
        const bit = ((vbits >>> i) & 1) === 1;
        const a = size - 11 + (i % 3);
        const b = Math.floor(i / 3);
        setFunc(b, a, bit);
        setFunc(a, b, bit);
      }
    }

    // Записываем кодовые слова зигзагом справа налево
    const codewords = buildCodewords(bytes, version);
    let bitIdx = 0;
    const totalBits = codewords.length * 8;
    let upward = true;
    for (let right = size - 1; right >= 1; right -= 2) {
      if (right === 6) right = 5;
      for (let vert = 0; vert < size; vert++) {
        const r = upward ? size - 1 - vert : vert;
        for (let j = 0; j < 2; j++) {
          const c = right - j;
          if (!isFunc[r][c]) {
            let dark = false;
            if (bitIdx < totalBits) {
              dark = ((codewords[bitIdx >>> 3] >>> (7 - (bitIdx & 7))) & 1) === 1;
              bitIdx++;
            }
            modules[r][c] = dark ? 1 : 0;
          }
        }
      }
      upward = !upward;
    }

    const maskFn = (mask, r, c) => {
      switch (mask) {
        case 0: return (r + c) % 2 === 0;
        case 1: return r % 2 === 0;
        case 2: return c % 3 === 0;
        case 3: return (r + c) % 3 === 0;
        case 4: return (Math.floor(r / 2) + Math.floor(c / 3)) % 2 === 0;
        case 5: return ((r * c) % 2) + ((r * c) % 3) === 0;
        case 6: return (((r * c) % 2) + ((r * c) % 3)) % 2 === 0;
        default: return (((r + c) % 2) + ((r * c) % 3)) % 2 === 0;
      }
    };

    const writeFormatBits = (mat, mask) => {
      const bits = formatBitsECC_M(mask);
      for (let i = 0; i <= 5; i++) mat[8][i] = (bits >>> (14 - i)) & 1;
      mat[8][7] = (bits >>> 8) & 1;
      mat[8][8] = (bits >>> 7) & 1;
      mat[7][8] = (bits >>> 6) & 1;
      for (let i = 9; i < 15; i++) mat[14 - i][8] = (bits >>> (14 - i)) & 1;

      for (let i = 0; i < 8; i++) mat[8][size - 1 - i] = (bits >>> i) & 1;
      for (let i = 8; i < 15; i++) mat[size - 15 + i][8] = (bits >>> i) & 1;
      mat[size - 8][8] = 1;
    };

    const penaltyScore = (mat) => {
      let score = 0;
      for (let r = 0; r < size; r++) {
        let runColor = mat[r][0];
        let runLen = 1;
        for (let c = 1; c < size; c++) {
          if (mat[r][c] === runColor) {
            runLen++;
            if (runLen === 5) score += 3;
            else if (runLen > 5) score += 1;
          } else {
            runColor = mat[r][c];
            runLen = 1;
          }
        }
      }
      for (let c = 0; c < size; c++) {
        let runColor = mat[0][c];
        let runLen = 1;
        for (let r = 1; r < size; r++) {
          if (mat[r][c] === runColor) {
            runLen++;
            if (runLen === 5) score += 3;
            else if (runLen > 5) score += 1;
          } else {
            runColor = mat[r][c];
            runLen = 1;
          }
        }
      }
      for (let r = 0; r < size - 1; r++) {
        for (let c = 0; c < size - 1; c++) {
          const v = mat[r][c];
          if (v === mat[r][c + 1] && v === mat[r + 1][c] && v === mat[r + 1][c + 1]) score += 3;
        }
      }
      return score;
    };

    let bestMask = 0;
    let bestPenalty = Infinity;
    let bestMat = null;

    for (let mask = 0; mask < 8; mask++) {
      const cand = modules.map((row) => Uint8Array.from(row));
      for (let r = 0; r < size; r++) {
        for (let c = 0; c < size; c++) {
          if (!isFunc[r][c] && maskFn(mask, r, c)) cand[r][c] ^= 1;
        }
      }
      writeFormatBits(cand, mask);
      const pen = penaltyScore(cand);
      if (pen < bestPenalty) {
        bestPenalty = pen;
        bestMask = mask;
        bestMat = cand;
      }
    }
    writeFormatBits(bestMat, bestMask);
    return { size, modules: bestMat };
  }

  function toSVG(text, opts) {
    const options = opts || {};
    const dark = options.dark || '#000000';
    const light = options.light || '#F4F0EB';
    const margin = options.margin !== undefined ? Number(options.margin) : 2;
    const pixelSize = options.size || 176;
    const qr = createMatrix(text);
    const total = qr.size + margin * 2;
    let path = '';
    for (let r = 0; r < qr.size; r++) {
      for (let c = 0; c < qr.size; c++) {
        if (qr.modules[r][c]) {
          path += 'M' + (c + margin) + ',' + (r + margin) + 'h1v1h-1z';
        }
      }
    }
    return (
      '<svg xmlns="http://www.w3.org/2000/svg" width="' +
      pixelSize +
      '" height="' +
      pixelSize +
      '" viewBox="0 0 ' +
      total +
      ' ' +
      total +
      '" shape-rendering="crispEdges" role="img" aria-label="QR-код ' +
      String(text).replace(/"/g, '&quot;') +
      '">' +
      '<rect width="100%" height="100%" fill="' +
      light +
      '"/>' +
      '<path d="' +
      path +
      '" fill="' +
      dark +
      '"/>' +
      '</svg>'
    );
  }

  global.ClubQR = { createMatrix, toSVG };
})(typeof window !== 'undefined' ? window : globalThis);
