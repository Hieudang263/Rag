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

export interface DryRunPreviewData {
  total_files?: number;
  total_chunks?: number;
  total_bytes?: number;
  [key: string]: unknown;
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
  const [runningIngest, setRunningIngest] = useState<boolean>(false);

  // --- Upload State ---
  const [uploadFiles, setUploadFiles] = useState<File[]>([]);
  const [uploading, setUploading] = useState<boolean>(false);
  const [autoRun, setAutoRun] = useState<boolean>(true);
  const [dryRun, setDryRun] = useState<boolean>(false);
  const [dryRunPreview, setDryRunPreview] = useState<DryRunPreviewData | null>(null);

  // --- Admin Auth Modal State ---
  const [authModal, setAuthModal] = useState<{
    isOpen: boolean;
    actionType: 'delete_file' | 'delete_folder' | 'access_link';
    targetSource?: string;
    targetFolder?: string;
    targetUrl?: string;
    targetLabel?: string;
  } | null>(null);
  const [authError, setAuthError] = useState<string | null>(null);
  const [adminPassword, setAdminPassword] = useState<string>('');

  const fetchFiles = useCallback(async () => {
    setLoading(true);
    try {
      const res = await fetch(`${apiBase}/ingest/files`);
      if (res.ok) {
        const data = await res.json();
        setFiles(data.files || []);
      }
    } catch {
      setMessage({ type: 'error', text: 'Lỗi khi tải danh sách file inbox.' });
    } finally {
      setLoading(false);
    }
  }, [apiBase]);

  useEffect(() => {
    const timer = setTimeout(() => {
      fetchFiles();
    }, 0);
    const interval = setInterval(fetchFiles, 15000);
    return () => {
      clearTimeout(timer);
      clearInterval(interval);
    };
  }, [fetchFiles]);

  const handleFileSelect = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files) {
      const selected = Array.from(e.target.files);
      setUploadFiles((prev) => [...prev, ...selected]);
    }
  };

  const handleRemoveUploadFile = (index: number) => {
    setUploadFiles((prev) => prev.filter((_, i) => i !== index));
  };

  const handleUploadSubmit = async () => {
    if (uploadFiles.length === 0) return;
    setUploading(true);
    setMessage(null);
    setDryRunPreview(null);

    const formData = new FormData();
    uploadFiles.forEach((file) => {
      formData.append('files', file);
    });

    try {
      const queryParams = new URLSearchParams({
        auto_run: String(autoRun),
        dry_run: String(dryRun),
      });
      const res = await fetch(`${apiBase}/ingest/upload?${queryParams.toString()}`, {
        method: 'POST',
        body: formData,
      });
      const data = await res.json();
      if (res.ok) {
        setMessage({
          type: 'success',
          text: data.message || `Đã tải lên ${uploadFiles.length} file thành công.`,
        });
        if (data.dry_run_preview) {
          setDryRunPreview(data.dry_run_preview);
        }
        setUploadFiles([]);
        await fetchFiles();
      } else {
        setMessage({
          type: 'error',
          text: data.detail || 'Tải file lên thất bại.',
        });
      }
    } catch {
      setMessage({ type: 'error', text: 'Lỗi kết nối khi tải file lên.' });
    } finally {
      setUploading(false);
    }
  };

  const handleRunFullIngest = async () => {
    setRunningIngest(true);
    setMessage(null);
    try {
      const res = await fetch(`${apiBase}/ingest/run`, {
        method: 'POST',
      });
      const data = await res.json();
      if (res.ok) {
        setMessage({
          type: 'success',
          text: `Đã kích hoạt quét lại toàn bộ kho dữ liệu (data/). Tạo Job ID: ${data.job_id} với ${data.docs_total ?? 0} tài liệu.`,
        });
        await fetchFiles();
      } else {
        setMessage({
          type: 'error',
          text: data.detail || 'Kích hoạt nạp liệu thất bại.',
        });
      }
    } catch {
      setMessage({ type: 'error', text: 'Lỗi kết nối khi gọi API /ingest/run.' });
    } finally {
      setRunningIngest(false);
    }
  };

  const openDeleteAuthModal = (source: string) => {
    setAuthError(null);
    setAdminPassword('');
    setAuthModal({ isOpen: true, actionType: 'delete_file', targetSource: source });
  };

  const openCleanFolderAuthModal = (folderName: string) => {
    setAuthError(null);
    setAdminPassword('');
    setAuthModal({ isOpen: true, actionType: 'delete_folder', targetFolder: folderName });
  };

  const openLinkAuthModal = (sourceName: string, url: string, label: string) => {
    setAuthError(null);
    setAdminPassword('');
    setAuthModal({
      isOpen: true,
      actionType: 'access_link',
      targetSource: sourceName,
      targetUrl: url,
      targetLabel: label,
    });
  };

  const handleConfirmAuthAction = async () => {
    if (!authModal) return;
    const { actionType, targetSource, targetFolder, targetUrl } = authModal;
    const pwd = adminPassword.trim();
    if (!pwd) {
      setAuthError('Vui lòng nhập mật khẩu admin để xác nhận.');
      return;
    }
    setAuthError(null);

    // Xử lý xác thực TRUY CẬP LINK CLOUD
    if (actionType === 'access_link' && targetUrl) {
      try {
        const res = await fetch(`${apiBase}/ingest/verify-admin`, {
          method: 'POST',
          headers: { 'X-Admin-Password': pwd },
        });
        if (res.ok) {
          setAuthModal(null);
          setMessage(null);
          window.open(targetUrl, '_blank', 'noopener,noreferrer');
        } else {
          const errData = await res.json().catch(() => ({}));
          setAuthError(errData.detail || 'Mật khẩu admin không đúng.');
        }
      } catch {
        setAuthError('Lỗi kết nối khi kiểm tra mật khẩu.');
      }
      return;
    }

    // Xử lý XÓA FILE hoặc DỌN THƯ MỤC
    setAuthModal(null);
    setMessage(null);

    try {
      if (actionType === 'delete_file' && targetSource) {
        setDeletingSource(targetSource);
        const res = await fetch(
          `${apiBase}/ingest/files?source=${encodeURIComponent(targetSource)}`,
          {
            method: 'DELETE',
            headers: { 'X-Admin-Password': pwd },
          }
        );
        if (res.ok) {
          setMessage({
            type: 'success',
            text: `Đã xóa file "${targetSource}" và dọn vector Qdrant thành công.`,
          });
          await fetchFiles();
        } else {
          const errData = await res.json();
          setMessage({
            type: 'error',
            text: errData.detail || 'Xóa file thất bại. Mật khẩu có thể không đúng.',
          });
        }
      } else if (actionType === 'delete_folder' && targetFolder) {
        setCleaningFolder(targetFolder);
        const res = await fetch(
          `${apiBase}/ingest/files?folder=${encodeURIComponent(targetFolder)}`,
          {
            method: 'DELETE',
            headers: { 'X-Admin-Password': pwd },
          }
        );
        if (res.ok) {
          const data = await res.json();
          setMessage({
            type: 'success',
            text: `Đã dọn sạch ${data.deleted_count || 'các'} file từ thư mục "${targetFolder}" và Qdrant.`,
          });
          await fetchFiles();
        } else {
          const errData = await res.json();
          setMessage({
            type: 'error',
            text: errData.detail || 'Dọn thư mục thất bại. Mật khẩu có thể không đúng.',
          });
        }
      }
    } catch {
      setMessage({ type: 'error', text: 'Lỗi kết nối khi thao tác.' });
    } finally {
      setDeletingSource(null);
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
            onClick={handleRunFullIngest}
            disabled={runningIngest}
            className="px-3 py-1.5 text-xs font-bold bg-indigo-50 hover:bg-indigo-100 text-indigo-700 border border-indigo-200 rounded-lg transition flex items-center gap-1.5 shadow-sm"
            title="Kích hoạt quét lại toàn bộ thư mục data/ (inbox, gdrive, s3, email, telegram) và phát event nạp liệu vào Qdrant"
          >
            <span>{runningIngest ? '⏳' : '⚡'}</span>
            <span>{runningIngest ? 'Đang kích hoạt...' : 'Quét & Nạp Tất Cả Dữ Liệu (/run)'}</span>
          </button>

          <button
            onClick={() => openCleanFolderAuthModal('openwebui')}
            disabled={cleaningFolder === 'openwebui'}
            className="px-3 py-1.5 text-xs font-bold bg-red-50 hover:bg-red-100 text-red-600 border border-red-200 rounded-lg transition flex items-center gap-1.5"
            title="Xóa toàn bộ file do OpenWebUI upload trong thư mục data/inbox/openwebui/ và xóa vector Qdrant (cần mật khẩu admin)"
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

      {/* Upload Box (/ingest/upload) */}
      <div className="bg-gradient-to-br from-indigo-50/70 via-purple-50/50 to-white rounded-2xl border-2 border-dashed border-indigo-200 hover:border-indigo-400 transition-all p-5 space-y-4 shadow-sm">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div>
            <h3 className="text-sm font-bold text-slate-800 flex items-center gap-2">
              <span>📤 Tải Lên Tài Liệu Vào Inbox (/upload)</span>
              <span className="text-[10px] font-semibold px-2.5 py-0.5 rounded-full bg-indigo-100 text-indigo-700">
                PDF, DOCX, CSV, TXT, OCR Image
              </span>
            </h3>
            <p className="text-xs text-slate-500 mt-1">
              Tải tài liệu trực tiếp lên thư mục <code>data/inbox/manual/</code> và kích hoạt pipeline xử lý nạp liệu ngay lập tức.
            </p>
          </div>
          <label className="cursor-pointer inline-flex items-center gap-1.5 px-3.5 py-2 text-xs font-bold bg-indigo-600 hover:bg-indigo-700 text-white rounded-xl shadow-sm transition">
            <span>➕</span>
            <span>Chọn file tải lên</span>
            <input
              type="file"
              multiple
              onChange={handleFileSelect}
              className="hidden"
            />
          </label>
        </div>

        {uploadFiles.length > 0 && (
          <div className="space-y-3 bg-white/80 rounded-xl p-3 border border-indigo-100">
            <div className="text-xs font-semibold text-slate-700 flex items-center justify-between">
              <span>Danh sách file đã chọn ({uploadFiles.length}):</span>
              <button
                onClick={() => setUploadFiles([])}
                className="text-[11px] text-red-600 hover:text-red-700 font-bold"
              >
                Xóa tất cả
              </button>
            </div>
            <div className="flex flex-wrap gap-2 max-h-32 overflow-y-auto">
              {uploadFiles.map((f, i) => (
                <div
                  key={i}
                  className="flex items-center gap-2 bg-indigo-50 text-indigo-900 px-2.5 py-1 rounded-lg text-xs font-medium border border-indigo-200"
                >
                  <span className="truncate max-w-[180px]" title={f.name}>{f.name}</span>
                  <span className="text-[10px] text-indigo-500 font-mono">({formatSize(f.size)})</span>
                  <button
                    onClick={() => handleRemoveUploadFile(i)}
                    className="text-indigo-400 hover:text-red-600 font-bold ml-1"
                    title="Xóa file này"
                  >
                    ✕
                  </button>
                </div>
              ))}
            </div>

            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pt-2 border-t border-slate-100 text-xs">
              <div className="flex flex-wrap items-center gap-4">
                <label className="inline-flex items-center gap-1.5 cursor-pointer font-semibold text-slate-700">
                  <input
                    type="checkbox"
                    checked={autoRun}
                    onChange={(e) => setAutoRun(e.target.checked)}
                    disabled={dryRun}
                    className="rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
                  />
                  <span>Tự động chạy nạp liệu (auto_run)</span>
                </label>
                <label className="inline-flex items-center gap-1.5 cursor-pointer font-semibold text-slate-700">
                  <input
                    type="checkbox"
                    checked={dryRun}
                    onChange={(e) => setDryRun(e.target.checked)}
                    className="rounded border-slate-300 text-purple-600 focus:ring-purple-500"
                  />
                  <span>Chế độ kiểm tra thử (dry_run - không ghi Qdrant)</span>
                </label>
              </div>

              <button
                onClick={handleUploadSubmit}
                disabled={uploading}
                className="px-4 py-2 text-xs font-bold bg-gradient-to-r from-indigo-600 to-purple-600 hover:from-indigo-700 hover:to-purple-700 text-white rounded-xl shadow-md transition flex items-center justify-center gap-1.5"
              >
                <span>{uploading ? '⏳' : '🚀'}</span>
                <span>{uploading ? 'Đang tải lên & xử lý...' : `Tải lên ${uploadFiles.length} file`}</span>
              </button>
            </div>
          </div>
        )}

        {dryRunPreview && (
          <div className="bg-purple-50/80 rounded-xl p-4 border border-purple-200 text-xs space-y-2">
            <div className="font-bold text-purple-900 flex items-center justify-between">
              <span>📋 Kết quả ước tính kiểm tra thử (Dry-run Preview)</span>
              <button onClick={() => setDryRunPreview(null)} className="text-purple-500 hover:text-purple-700 font-bold">✕</button>
            </div>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 font-mono">
              <div className="bg-white p-2 rounded-lg border border-purple-100">
                <div className="text-[10px] text-slate-500">Tổng số file</div>
                <div className="text-sm font-bold text-slate-800">{dryRunPreview.total_files ?? 0}</div>
              </div>
              <div className="bg-white p-2 rounded-lg border border-purple-100">
                <div className="text-[10px] text-slate-500">Ước tính chunk</div>
                <div className="text-sm font-bold text-purple-700">{dryRunPreview.total_chunks ?? 0}</div>
              </div>
              <div className="bg-white p-2 rounded-lg border border-purple-100">
                <div className="text-[10px] text-slate-500">Kích thước</div>
                <div className="text-sm font-bold text-slate-800">{formatSize(dryRunPreview.total_bytes ?? 0)}</div>
              </div>
            </div>
          </div>
        )}
      </div>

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
                className={`px-2.5 py-1 rounded-md font-bold transition ${
                  filterFolder === folder
                    ? 'bg-indigo-600 text-white'
                    : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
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
        <table className="w-full text-left border-collapse">
          <thead>
            <tr className="border-b border-slate-200 bg-slate-50/75 text-[11px] font-bold text-slate-500 uppercase tracking-wider">
              <th className="p-3">File Name / Source</th>
              <th className="p-3">Folder</th>
              <th className="p-3 text-right">Kích Thước</th>
              <th className="p-3 text-right">Ngày Sửa</th>
              <th className="p-3 text-center">Hành Động</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 text-xs">
            {loading && files.length === 0 ? (
              <tr>
                <td colSpan={5} className="p-8 text-center text-slate-400 font-medium">
                  ⏳ Đang tải danh sách file...
                </td>
              </tr>
            ) : filteredFiles.length === 0 ? (
              <tr>
                <td colSpan={5} className="p-8 text-center text-slate-400 font-medium">
                  📭 Không có file nào trong inbox (thư mục {filterFolder}).
                </td>
              </tr>
            ) : (
              filteredFiles.map((file) => (
                <tr key={file.source} className="hover:bg-slate-50/50 transition">
                  <td className="p-3 font-semibold text-slate-800">
                    <div className="flex items-center gap-2">
                      <span>📄</span>
                      <div>
                        <div className="text-slate-900 font-bold">{file.display_name || file.filename}</div>
                        <div className="text-[10px] text-slate-400 font-mono">{file.source}</div>
                      </div>
                    </div>
                  </td>
                  <td className="p-3">
                    <span className="px-2 py-0.5 rounded-md bg-slate-100 text-slate-600 text-[11px] font-bold">
                      {file.folder}
                    </span>
                  </td>
                  <td className="p-3 text-right font-mono text-slate-600">{formatSize(file.size_bytes)}</td>
                  <td className="p-3 text-right text-slate-500 font-mono">
                    {new Date(file.modified_at * 1000).toLocaleString('vi-VN')}
                  </td>
                  <td className="p-3 text-center">
                    {isCloudSource(file.source, file.folder) ? (
                      <button
                        onClick={() => {
                          const linkInfo = getCloudSourceLink(file.source);
                          openLinkAuthModal(file.source, linkInfo.url, linkInfo.label);
                        }}
                        className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs font-bold border transition ${getCloudSourceLink(file.source).color}`}
                        title="Yêu cầu mật khẩu admin để mở liên kết Cloud"
                      >
                        <span>{getCloudSourceLink(file.source).label}</span>
                        <span className="text-[10px]">↗</span>
                      </button>
                    ) : (
                      <button
                        onClick={() => openDeleteAuthModal(file.source)}
                        disabled={deletingSource === file.source}
                        className="px-2.5 py-1 rounded-lg text-xs font-bold bg-red-50 text-red-600 hover:bg-red-100 hover:text-red-700 transition border border-red-200"
                        title="Xóa file khỏi disk và xóa điểm vector trong Qdrant (cần mật khẩu admin)"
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

      {/* Modal Xác nhận mật khẩu Admin cho MỌI hành động (Xóa file/folder, Truy cập link) */}
      {authModal?.isOpen && (
        <div className="fixed inset-0 bg-slate-900/60 backdrop-blur-sm z-50 flex items-center justify-center p-4 animate-fadeIn">
          <div className="bg-white rounded-2xl shadow-2xl max-w-md w-full p-6 border border-slate-200 space-y-4">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <h3 className="text-base font-bold text-slate-800 flex items-center gap-2">
                <span>🔐</span>
                <span>
                  {authModal.actionType === 'access_link'
                    ? 'Xác nhận Quyền Admin để Mở Liên Kết'
                    : 'Xác nhận Quyền Admin để Xóa'}
                </span>
              </h3>
              <button
                onClick={() => setAuthModal(null)}
                className="text-slate-400 hover:text-slate-600 font-bold"
              >
                ✕
              </button>
            </div>

            <div className="text-xs text-slate-600 space-y-2">
              <p>
                {authModal.actionType === 'access_link' ? (
                  <>
                    Bạn đang yêu cầu truy cập liên kết gốc từ Cloud cho tài liệu{' '}
                    <strong className="text-indigo-600 font-mono">
                      {authModal.targetLabel || authModal.targetSource}
                    </strong>
                    .
                  </>
                ) : authModal.actionType === 'delete_file' ? (
                  <>
                    Bạn đang yêu cầu xóa file{' '}
                    <strong className="text-red-600 font-mono">{authModal.targetSource}</strong>{' '}
                    khỏi ổ cứng và toàn bộ vector trong Qdrant.
                  </>
                ) : (
                  <>
                    Bạn đang yêu cầu xóa toàn bộ file thuộc thư mục{' '}
                    <strong className="text-red-600 font-mono">{authModal.targetFolder}</strong>{' '}
                    khỏi ổ cứng và Qdrant.
                  </>
                )}
              </p>
              <p className="font-semibold text-slate-700">
                Vui lòng nhập mật khẩu admin để xác nhận hành động này:
              </p>
            </div>

            {authError && (
              <div className="p-2.5 rounded-lg bg-red-50 text-red-700 border border-red-200 text-xs font-semibold">
                ⚠️ {authError}
              </div>
            )}

            <div>
              <input
                type="password"
                autoFocus
                placeholder="Nhập mật khẩu..."
                value={adminPassword}
                onChange={(e) => setAdminPassword(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') {
                    handleConfirmAuthAction();
                  }
                }}
                className="w-full px-3.5 py-2.5 text-xs bg-slate-50 border border-slate-300 rounded-xl focus:outline-none focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 font-mono text-slate-800"
              />
            </div>

            <div className="flex items-center justify-end gap-2 pt-2">
              <button
                onClick={() => setAuthModal(null)}
                className="px-4 py-2 text-xs font-bold bg-slate-100 hover:bg-slate-200 text-slate-700 rounded-xl transition"
              >
                Hủy
              </button>
              <button
                onClick={handleConfirmAuthAction}
                className={`px-4 py-2 text-xs font-bold text-white rounded-xl shadow-md transition flex items-center gap-1.5 ${
                  authModal.actionType === 'access_link'
                    ? 'bg-indigo-600 hover:bg-indigo-700'
                    : 'bg-red-600 hover:bg-red-700'
                }`}
              >
                <span>{authModal.actionType === 'access_link' ? '↗' : '🗑️'}</span>
                <span>
                  {authModal.actionType === 'access_link' ? 'Xác Nhận Truy Cập' : 'Xác Nhận Xóa'}
                </span>
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
