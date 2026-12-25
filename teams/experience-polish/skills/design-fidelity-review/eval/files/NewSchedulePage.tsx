/*********************************************************************************
 ** Copyright (C), 2019-2029, OPLUS Mobile Comm Corp., Ltd
 ** All rights reserved.
 **
 ** File: - NewSchedulePage.tsx
 ** Description: 设计还原走查评测用例输入：新建日程页实现
 ** Version: 1.0
 ** Date: 2026/12/25
 ** Author: limao2@Apps.Gallery
 **
 ** ------------------------------- Revision History: ----------------------------
 ** <author> <date> <version> <desc>
 ** ------------------------------------------------------------------------------
 ** limao2@Apps.Gallery 2026/12/25 1.0 INIT
 *********************************************************************************/
import React, { useState } from 'react';
import { tokens } from '@/design/tokens';
import { createSchedule } from '@/api/schedule';
import { toast, confirm } from '@/ui';

export function NewSchedulePage({ onClose }: { onClose: () => void }) {
  const [title, setTitle] = useState('');
  const [form, setForm] = useState({ start: '', end: '', remind: '15m', note: '' });
  const [error, setError] = useState('');

  const save = async () => {
    try {
      await createSchedule({ title, ...form });
      onClose();
      toast('已创建日程');
    } catch (e) {
      setError('日程未保存，请检查网络后重试');
    }
  };

  const cancel = async () => {
    if (title || form.note) {
      const ok = await confirm({ title: '放弃此日程？', okText: '放弃', cancelText: '继续编辑' });
      if (!ok) return;
    }
    onClose();
  };

  return (
    <div style={{ background: '#FFFFFF', minHeight: '100vh' }}>
      <header style={{ display: 'flex', alignItems: 'center', height: 44, padding: '0 17px' }}>
        <button onClick={cancel} style={{ color: tokens.color.text.secondary }}>取消</button>
        <span style={{ flex: '1 0 auto', whiteSpace: 'nowrap', textAlign: 'center', color: tokens.color.text.primary }}>
          {title || '新建日程'}
        </span>
        <button disabled={!title} onClick={save} style={{ color: tokens.color.action.primary }}>保存</button>
      </header>
      {error && <div role="alert" style={{ color: tokens.color.status.danger }}>{error}</div>}
      <main style={{ padding: '0 17px' }}>
        <input
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          placeholder="标题"
          style={{ fontSize: tokens.font.body.size, color: tokens.color.text.primary }}
        />
        {/* 开始时间、结束时间、提醒、备注表单项省略，均使用 tokens */}
      </main>
    </div>
  );
}
