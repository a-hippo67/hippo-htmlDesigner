/* ==========================================================================
   store.js — localStorage 封装（带 hd. 前缀，全部 try/catch 防炸）
   ========================================================================== */
(function (global) {
  'use strict';

  var HD = global.HD;
  var PREFIX = 'hd.';

  HD.store = {
    get: function (key, dft) {
      try {
        var raw = localStorage.getItem(PREFIX + key);
        if (raw == null) return dft;
        return JSON.parse(raw);
      } catch (e) { return dft; }
    },
    set: function (key, val) {
      try { localStorage.setItem(PREFIX + key, JSON.stringify(val)); return true; }
      catch (e) { return false; }
    },
    del: function (key) {
      try { localStorage.removeItem(PREFIX + key); } catch (e) { /* noop */ }
    }
  };

})(window);
