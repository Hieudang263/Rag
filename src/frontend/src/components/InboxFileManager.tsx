'use client';

import React, { useState, useEffect, useCallback } from 'react';

export interface InboxFileItem {
  source: string;
  filename: string;
  display_name: string;
  folder: string;
  size_bytes: number;
  modified_at: number;
}

interface InboxFileManagerProps {
  apiBase: string;
}

export default function InboxFileManager({ apiBase }: InboxFileManagerProps) {
  const [files, setFiles] = useState<InboxFileItem[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [deletingSource, setDeletingSource] = useState<string | null>(null);
  const [cleaningFolder, setCleaningFolder] = useState<string | null>(null);
  const [message, setMessage] = useState<{ type: 'success' | 'error'; text: string } | null>(null);
  const [filterFolder, setFilterFolder] = useState<string>('all');

  const fetchFiles = useCallback(async () => {
    setLoading(true);
    try {
      const res = await fetch(`${apiBase}/ingest/files`);
      if (res.ok) {
        const data = await res.json();
        setFiles(data.files || []);
      }
    } catch (err) {
      console.error('Lỗi khi tải danh sách file inbox:', err);
    } finally {
      setLoading(false);
    }
  }, [apiBase]);

  useEffect(() => {
    fetchFiles();
    const interval = setInterval(fetchFiles, 15000);
    return () => clearInterval(interval);
  }, [fetchFiles]);

  const handleDeleteFile = async (source: string) => {
    if (!window.confirm(`Bạn có chắc muốn xóa file "${source}" khỏi ổ cứng và xóa điểm vector trong Qdrant?`)) {
      return;
    }
    setDeletingSource(source);
    setMessage(null);
    try {
      const res = await fetch(`${apiBase}/ingest/files?source=${encodeURIComponent(source)}`, {
        method: 'DELETE',
      });
      if (res.ok) {
        setMessage({ type: 'success', text: `Đã xóa file "${source}" và dọn vector Qdrant thành công.` });
        await fetchFiles();
      } else {
        const errData = await res.json();
        setMessage({ type: 'error', text: errData.detail || 'Xóa file thất bại.' });
      }
    } catch (err) {
      setMessage({ type: 'error', text: 'Lỗi kết nối khi xóa file.' });
    } finally {
      setDeletingSource(null);
    }
  };

  const handleCleanFolder = async (folderName: string) => {
    if (!window.confirm(`XÁC NHẬN: Bạn có chắc muốn xóa toàn bộ file trong thư mục "${folderName}" và toàn bộ điểm vector tương ứng khỏi Qdrant?`)) {
      return;
    }
    setCleaningFolder(folderName);
    setMessage(null);
    try {
      const res = await fetch(`${apiBase}/ingest/files?folder=${encodeURIComponent(folderName)}`, {
        method: 'DELETE',
      });
      if (res.ok) {
        const data = await res.json();
        setMessage({ type: 'success', text: `Đã dọn sạch ${data.deleted_count} file từ thư mục "${folderName}" và Qdrant.` });
        await fetchFiles();
      } else {
        const errData = await res.json();
        setMessage({ type: 'error', text: errData.detail || 'Dọn thư mục thất bại.' });
      }
    } catch (err) {
      setMessage({ type: 'error', text: 'Lỗi kết nối khi dọn thư mục.' });
    } finally {
      setCleaningFolder(null);
    }
  };

  const isCloudSource = (source: string, folder: string) => {
    return (
      source.startsWith('gdrive/') ||
      source.startsWith('s3/') ||
      source.startsWith('email/') ||
      source.startsWith('telegram/') ||
      ['gdrive', 's3', 'email', 'telegram'].some((prefix) => folder.includes(prefix))
    );
  };

  const getCloudSourceLink = (source: string) => {
    if (source.startsWith('gdrive/') || source.includes('gdrive')) {
      return { url: 'https://drive.google.com/drive/folders/12RVkpFhAmcMjs50-25Xj_BV7-wLSVjqW?usp=sharing', label: '🔗 Google Drive Cloud', color: 'bg-emerald-50 text-emerald-700 border-emerald-200 hover:bg-emerald-100' };
    }
    if (source.startsWith('s3/')) {
      return { url: 'https://s3.console.aws.amazon.com', label: '🔗 AWS S3 Bucket', color: 'bg-amber-50 text-amber-700 border-amber-200 hover:bg-amber-100' };
    }
    if (source.startsWith('email/')) {
      return { url: 'https://mail.google.com', label: '🔗 Email IMAP', color: 'bg-purple-50 text-purple-700 border-purple-200 hover:bg-purple-100' };
    }
    if (source.startsWith('telegram/')) {
      return { url: 'https://web.telegram.org', label: '🔗 Telegram Chat', color: 'bg-sky-50 text-sky-700 border-sky-200 hover:bg-sky-100' };
    }
    return { url: '#', label: '🔗 Cloud Storage', color: 'bg-slate-50 text-slate-700 border-slate-200' };
  };

  const filteredFiles = files
    .filter((f) => f.filename !== '.gitkeep' && !f.filename.startsWith('.'))
    .filter((f) => {
      if (filterFolder === 'all') return true;
      return f.folder === filterFolder;
    });

  const formatSize = (bytes: number) => {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  };

  const folders = Array.from(new Set(files.map((f) => f.folder)));

  return (
    <div className="bg-white/90 rounded-2xl border border-slate-200 shadow-sm p-6 space-y-4">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h2 className="text-lg font-bold text-slate-800 flex items-center gap-2">
            <span>🗃️ Quản Lý File Tải Lên (Inbox & OpenWebUI Temporary Files)</span>
            <span className="text-xs font-bold px-2.5 py-0.5 rounded-full bg-indigo-100 text-indigo-700">
              {files.length} file
            </span>
          </h2>
          <p className="text-xs text-slate-500 mt-1">
            Quản lý và xóa file vật lý trong thư mục <code>data/inbox/</code> (bao gồm file tạm OpenWebUI). Khi xóa tại đây, hệ thống sẽ tự động xóa file trên disk và xóa sạch vector trên Qdrant.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            onClick={fetchFiles}
            disabled={loading}
            className="px-3 py-1.5 text-xs font-bold bg-slate-100 hover:bg-slate-200 text-slate-700 rounded-lg transition flex items-center gap-1.5"
          >
            <span>{loading ? '⏳' : '🔄'}</span>
            <span>Làm mới</span>
          </button>

          <button
            onClick={() => handleCleanFolder('openwebui')}
            disabled={cleaningFolder === 'openwebui'}
            className="px-3 py-1.5 text-xs font-bold bg-red-50 hover:bg-red-100 text-red-600 border border-red-200 rounded-lg transition flex items-center gap-1.5"
            title="Xóa toàn bộ file do OpenWebUI upload trong thư mục data/inbox/openwebui/ và xóa vector Qdrant"
          >
            <span>🧹</span>
            <span>{cleaningFolder === 'openwebui' ? 'Đang dọn...' : 'Dọn file tạm OpenWebUI'}</span>
          </button>
        </div>
      </div>

      {message && (
        <div
          className={`p-3 rounded-xl text-xs font-semibold flex items-center justify-between ${
            message.type === 'success' ? 'bg-emerald-50 text-emerald-700 border border-emerald-200' : 'bg-red-50 text-red-700 border border-red-200'
          }`}
        >
          <span>{message.text}</span>
          <button onClick={() => setMessage(null)} className="text-slate-400 hover:text-slate-600 font-bold ml-2">
            ✕
          </button>
        </div>
      )}

      {/* Bộ lọc theo thư mục */}
      {folders.length > 0 && (
        <div className="flex items-center gap-2 text-xs">
          <span className="text-slate-500 font-semibold">Lọc thư mục:</span>
          <button
            onClick={() => setFilterFolder('all')}
            className={`px-2.5 py-1 rounded-md font-bold transition ${
              filterFolder === 'all' ? 'bg-slate-800 text-white' : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
            }`}
          >
            Tất cả ({files.length})
          </button>
          {folders.map((folder) => {
            const count = files.filter((f) => f.folder === folder).length;
            return (
              <button
                key={folder}
                onClick={() => setFilterFolder(folder)}
                className={`px-2.5 py-1 rounded-md font-bold transition capitalize ${
                  filterFolder === folder
                    ? 'bg-indigo-600 text-white'
                    : 'bg-indigo-50 text-indigo-700 hover:bg-indigo-100'
                }`}
              >
                {folder} ({count})
              </button>
            );
          })}
        </div>
      )}

      {/* Bảng danh sách file */}
      <div className="overflow-x-auto rounded-xl border border-slate-200">
        <table className="w-full text-left border-collapse text-xs">
          <thead>
            <tr className="bg-slate-50 text-slate-600 font-bold uppercase tracking-wider border-b border-slate-200">
              <th className="p-3">Tên tài liệu / Đường dẫn</th>
              <th className="p-3">Thư mục</th>
              <th className="p-3 text-right">Kích thước</th>
              <th className="p-3 text-right">Cập nhật</th>
              <th className="p-3 text-center">Hành động</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {loading && files.length === 0 ? (
              <tr>
                <td colSpan={5} className="p-8 text-center text-slate-400">
                  Đang tải danh sách file...
                </td>
              </tr>
            ) : filteredFiles.length === 0 ? (
              <tr>
                <td colSpan={5} className="p-8 text-center text-slate-400">
                  Không có file nào trong thư mục được chọn.
                </td>
              </tr>
            ) : (
              filteredFiles.map((file) => (
                <tr key={file.source} className="hover:bg-slate-50/70 transition">
                  <td className="p-3">
                    <div className="font-bold text-slate-800">{file.display_name}</div>
                    <div className="text-[10px] text-slate-400 font-mono mt-0.5">{file.source}</div>
                  </td>
                  <td className="p-3">
                    <span
                      className={`px-2 py-0.5 rounded-full text-[10px] font-bold uppercase ${
                        file.folder === 'openwebui'
                          ? 'bg-purple-100 text-purple-700'
                          : file.folder === 'manual'
                          ? 'bg-blue-100 text-blue-700'
                          : 'bg-slate-100 text-slate-700'
                      }`}
                    >
                      {file.folder}
                    </span>
                  </td>
                  <td className="p-3 text-right font-mono text-slate-600">{formatSize(file.size_bytes)}</td>
                  <td className="p-3 text-right text-slate-500 font-mono">
                    {new Date(file.modified_at * 1000).toLocaleString('vi-VN')}
                  </td>
                  <td className="p-3 text-center">
                    {isCloudSource(file.source, file.folder) ? (
                      <a
                        href={getCloudSourceLink(file.source).url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs font-bold border transition ${getCloudSourceLink(file.source).color}`}
                        title="Tài liệu đồng bộ từ Cloud — Quản lý trực tiếp tại nguồn Cloud"
                      >
                        <span>{getCloudSourceLink(file.source).label}</span>
                        <span className="text-[10px]">↗</span>
                      </a>
                    ) : (
                      <button
                        onClick={() => handleDeleteFile(file.source)}
                        disabled={deletingSource === file.source}
                        className="px-2.5 py-1 rounded-lg text-xs font-bold bg-red-50 text-red-600 hover:bg-red-100 hover:text-red-700 transition border border-red-200"
                        title="Xóa file khỏi disk và xóa điểm vector trong Qdrant"
                      >
                        {deletingSource === file.source ? 'Đang xóa...' : '🗑️ Xóa file & Qdrant'}
                      </button>
                    )}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
