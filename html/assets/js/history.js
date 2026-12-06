/* ==========================================================================
   history.js — 撤销 / 重做栈（每个文件一份实例）
   快照 = 序列化后的 html 字符串
   ========================================================================== */
(function (global) {
  'use strict';

  var HD = global.HD;

  function History(capacity) {
    this.capacity = capacity || 200;
    this.entries = [];
    this.index = -1;
    this.labels = [];   // 每条快照对应的人类可读操作名
  }

  /** 压入一条新快照；与当前快照相同则忽略 */
  History.prototype.push = function (snapshot, label) {
    if (this.index >= 0 && this.entries[this.index] === snapshot) return false;
    // 在历史中间做了新操作 → 砍掉后面的“未来”
    this.entries = this.entries.slice(0, this.index + 1);
    this.labels = this.labels.slice(0, this.index + 1);
    this.entries.push(snapshot);
    this.labels.push(label || '编辑');
    if (this.entries.length > this.capacity) {
      this.entries.shift();
      this.labels.shift();
    }
    this.index = this.entries.length - 1;
    return true;
  };

  History.prototype.canUndo = function () { return this.index > 0; };
  History.prototype.canRedo = function () { return this.index < this.entries.length - 1; };

  History.prototype.undo = function () {
    if (!this.canUndo()) return null;
    this.index--;
    return { html: this.entries[this.index], label: this.labels[this.index] };
  };

  History.prototype.redo = function () {
    if (!this.canRedo()) return null;
    this.index++;
    return { html: this.entries[this.index], label: this.labels[this.index] };
  };

  History.prototype.current = function () { return this.index >= 0 ? this.entries[this.index] : null; };

  /** 当前这条快照的操作名（「上一步做了什么」）—— 状态栏/提示/回归断言用 */
  History.prototype.currentLabel = function () {
    return this.index >= 0 ? (this.labels[this.index] || '') : '';
  };

  History.prototype.size = function () { return this.entries.length; };

  /** 清除历史（保留当前状态作为唯一基线） */
  History.prototype.clear = function () {
    var cur = this.current();
    this.entries = cur == null ? [] : [cur];
    this.labels = ['当前状态'];
    this.index = this.entries.length - 1;
  };

  HD.History = History;

})(window);
