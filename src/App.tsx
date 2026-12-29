
import { useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import DatasetManager from "./DatasetManager";
import Editor from "@monaco-editor/react";
import ProjectIntelligence from "./ProjectIntelligence";
import {
  Activity, ArrowUpRight, Bell, Bot, Braces, Check, ChevronDown,
  ChevronRight, CircleHelp, Clock3, Code2, FileCode2, FileJson,
  Folder, FolderOpen, GitBranch, LayoutDashboard, Play, Plus,
  Settings2, ShieldAlert, ShieldCheck, Sparkles
} from "lucide-react";

const API = import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000";
const DEFAULT_INTENT = "Build a reliable e-commerce backend that can support 10,000 users.";

type Finding = {
  id: number;
  severity: "High" | "Medium" | "Low";
  riskScore: number;
  riskBand?: string;
  title: string;
  detail: string;
  file: string;
  line: number;
  category: string;
};

type Alternative = {
  id: string;
  title: string;
  approach: string;
  code: string;
  benefits: string[];
  tradeoffs: string[];
  risk_reduction: string;
};

type ProjectFile = {
  name: string;
  path: string;
  type: string;
};

type SavedProject = {
  id: string;
  project_name: string;
  total_files: number;
  created_at: string;
  description?: string | null;
};

type HistoryFinding = {
  id: string;
  category: string;
  severity: string;
  title: string;
  description?: string;
  file_path?: string;
  line_number?: number;
  recommendation?: string;
  is_verified?: number;
};

type HistoryRun = {
  id: string;
  created_at: string;
  intent?: string;
  total_findings: number;
  analysis_status: string;
  findings: HistoryFinding[];
};

type TreeNode = {
  name: string;
  path: string;
  type: "folder" | "file";
  children: TreeNode[];
};

type WorkspaceIndex = {
  functions: number;
  classes: number;
  imports: number;
  relationships: number;
  totalEntities: number;
};

const initialCode = `from database import db

def get_users():
    users = db.query("SELECT * FROM users")
    return users

def get_active_users():
    users = get_users()
    return [user for user in users if user["active"]]

def create_report():
    users = get_users()
    return {
        "total_users": len(users),
        "active_users": len([u for u in users if u["active"]])
    }
`;

const initialFindings: Finding[] = [
  {
    id: 1,
    severity: "High",
    riskScore: 84,
    riskBand: "High",
    title: "Unbounded data retrieval",
    detail: "get_users() loads every user into memory. As the dataset grows, this may increase memory use and response time.",
    file: "users.py",
    line: 4,
    category: "Scalability"
  },
  {
    id: 2,
    severity: "Medium",
    riskScore: 61,
    riskBand: "Moderate",
    title: "Repeated full-list processing",
    detail: "get_active_users() and create_report() both process the complete user list. Consider filtering or aggregating at the database layer.",
    file: "users.py",
    line: 8,
    category: "Performance"
  },
  {
    id: 3,
    severity: "Low",
    riskScore: 36,
    riskBand: "Low",
    title: "Database query has no explicit limit",
    detail: "A paginated query could make memory use and response size more predictable.",
    file: "users.py",
    line: 4,
    category: "Design"
  }
];

const demoFiles = [
  { name: "src", type: "folder", children: ["users.py", "products.py", "orders.py"] },
  { name: "tests", type: "folder", children: ["test_users.py", "test_orders.py"] },
  { name: "config.py", type: "python" },
  { name: "database.py", type: "python" },
  { name: "requirements.txt", type: "text" }
];

function buildTree(files: ProjectFile[]): TreeNode[] {
  const root: TreeNode[] = [];

  for (const file of files) {
    const parts = file.path.replace(/\\/g, "/").split("/").filter(Boolean);
    let currentLevel = root;
    let currentPath = "";

    parts.forEach((part, index) => {
      currentPath = currentPath ? `${currentPath}/${part}` : part;

      let node = currentLevel.find(item => item.name === part);

      if (!node) {
        const isFile = index === parts.length - 1;
        node = {
          name: part,
          path: currentPath,
          type: isFile ? "file" : "folder",
          children: []
        };
        currentLevel.push(node);
      }

      currentLevel = node.children;
    });
  }

  const sortNodes = (nodes: TreeNode[]) => {
    nodes.sort((a, b) => {
      if (a.type !== b.type) return a.type === "folder" ? -1 : 1;
      return a.name.localeCompare(b.name);
    });
    nodes.forEach(node => sortNodes(node.children));
  };

  sortNodes(root);
  return root;
}

function getLanguage(filename: string): string {
  const extension = filename.split(".").pop()?.toLowerCase();

  const languages: Record<string, string> = {
    py: "python",
    js: "javascript",
    jsx: "javascript",
    ts: "typescript",
    tsx: "typescript",
    html: "html",
    css: "css",
    json: "json",
    md: "markdown",
    sql: "sql",
    java: "java",
    c: "c",
    cpp: "cpp",
    h: "c",
    cs: "csharp",
    go: "go",
    rs: "rust",
    php: "php",
    xml: "xml",
    yaml: "yaml",
    yml: "yaml",
    sh: "shell",
    txt: "plaintext"
  };

  return languages[extension ?? ""] ?? "plaintext";
}

type AppUser = { id: string; name: string; email: string; role: "admin" | "developer" };

function App({ currentUser, onLogout }: { currentUser: AppUser; onLogout: () => void }) {
  const [activeNav, setActiveNav] = useState("Workspace");
  const [activeFile, setActiveFile] = useState("users.py");
  const [activePath, setActivePath] = useState("");
  const [code, setCode] = useState(initialCode);
  const [language, setLanguage] = useState("python");

  const [intent, setIntent] = useState(DEFAULT_INTENT);
  const [savingIntent, setSavingIntent] = useState(false);
  const [riskHistoryRuns, setRiskHistoryRuns] = useState<HistoryRun[]>([]);
  const [riskHistoryLoading, setRiskHistoryLoading] = useState(false);
  const [riskHistoryError, setRiskHistoryError] = useState("");

  const [intentEditing, setIntentEditing] = useState(false);
  const [analyzing, setAnalyzing] = useState(false);
  const [selectedFinding, setSelectedFinding] = useState(1);
  const [autoAnalysisStatus, setAutoAnalysisStatus] = useState("Auto-analysis ready · edits of 5+ lines");
  const autoAnalysisTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const lastAutoSnapshotRef = useRef(code);
  const [showAll, setShowAll] = useState(false);
  const [toast, setToast] = useState("");
  const [expanded, setExpanded] = useState<string[]>(["src", "tests"]);
  const [accepted, setAccepted] = useState<number[]>([]);
  const [tab, setTab] = useState("Predictions");

  const [projectId, setProjectId] = useState("");
  const [projectName, setProjectName] = useState("ShopSphere");
  const [projectTree, setProjectTree] = useState<TreeNode[] | null>(null);
  const [uploading, setUploading] = useState(false);
  const [loadingFile, setLoadingFile] = useState(false);
  const [projectError, setProjectError] = useState("");
  const [backendStatus, setBackendStatus] = useState<"checking" | "online" | "offline">("checking");
  const [liveFindings, setLiveFindings] = useState<Finding[] | null>(null);
  const [alternatives, setAlternatives] = useState<Alternative[]>([]);
  const [generatingAlternatives, setGeneratingAlternatives] = useState(false);
  const [savedProjects, setSavedProjects] = useState<SavedProject[]>([]);
  const [loadingProjects, setLoadingProjects] = useState(false);
  const [showProjectList, setShowProjectList] = useState(false);

  // Workspace project intelligence
  const [workspaceIndex, setWorkspaceIndex] = useState<WorkspaceIndex | null>(null);
  const [workspaceMemoryCount, setWorkspaceMemoryCount] = useState(0);
  const [workspaceMemoryPreview, setWorkspaceMemoryPreview] = useState("");
  const [loadingWorkspaceIntelligence, setLoadingWorkspaceIntelligence] = useState(false);

  // Prevent repeated automatic indexing attempts for the same project.
  const indexedProjectIds = useRef<Set<string>>(new Set());

  const fileInputRef = useRef<HTMLInputElement>(null);

  const allFindings = useMemo(
    () => projectId ? (liveFindings ?? []) : initialFindings,
    [projectId, liveFindings]
  );

  const findings = useMemo(
    () => allFindings.filter(f => !accepted.includes(f.id)),
    [allFindings, accepted]
  );

  const selected = findings.find(f => f.id === selectedFinding) ?? findings[0];

  const notify = (message: string) => {
    setToast(message);
    window.setTimeout(() => setToast(""), 3000);
  };

  const loadSavedProjects = async () => {
    setLoadingProjects(true);

    try {
      const response = await fetch(`${API}/api/projects`);
      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || "Could not load saved projects.");
      }

      setSavedProjects(data.projects ?? []);
    } catch (error) {
      const message =
        error instanceof Error ? error.message : "Could not load saved projects.";
      setProjectError(message);
    } finally {
      setLoadingProjects(false);
    }
  };

  useEffect(() => {
    void loadSavedProjects();
  }, []);

  useEffect(() => {
    let active = true;
    const checkBackend = async () => {
      try {
        const response = await fetch(`${API}/`, { cache: "no-store" });
        if (active) setBackendStatus(response.ok ? "online" : "offline");
      } catch {
        if (active) setBackendStatus("offline");
      }
    };
    void checkBackend();
    const interval = window.setInterval(checkBackend, 15000);
    return () => {
      active = false;
      window.clearInterval(interval);
    };
  }, []);

  useEffect(() => {
    if (activeNav !== "Risk history" || !projectId) {
      setRiskHistoryRuns([]);
      setRiskHistoryError("");
      return;
    }

    let cancelled = false;
    const loadRiskHistory = async () => {
      setRiskHistoryLoading(true);
      setRiskHistoryError("");
      try {
        const response = await fetch(`${API}/api/projects/${projectId}/risk-history?limit=100`);
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || "Could not load risk history.");
        if (!cancelled) setRiskHistoryRuns(Array.isArray(data.runs) ? data.runs : []);
      } catch (error) {
        if (!cancelled) {
          setRiskHistoryError(error instanceof Error ? error.message : "Could not load risk history.");
          setRiskHistoryRuns([]);
        }
      } finally {
        if (!cancelled) setRiskHistoryLoading(false);
      }
    };
    void loadRiskHistory();
    return () => { cancelled = true; };
  }, [activeNav, projectId]);

  // Load the project code index and project memory for the Workspace cards.
  useEffect(() => {
    if (!projectId) {
      setWorkspaceIndex(null);
      setWorkspaceMemoryCount(0);
      setWorkspaceMemoryPreview("");
      return;
    }

    let cancelled = false;

    const loadWorkspaceIntelligence = async () => {
      setLoadingWorkspaceIntelligence(true);

      try {
        let indexResponse = await fetch(
          `${API}/api/projects/${projectId}/index`
        );

        let indexData = await indexResponse.json();

        if (!indexResponse.ok) {
          throw new Error(indexData.detail || "Could not load project index.");
        }

        // Automatically index the project if it has not been indexed yet.
        if (
          Number(indexData.total_entities ?? 0) === 0 &&
          !indexedProjectIds.current.has(projectId)
        ) {
          indexedProjectIds.current.add(projectId);

          const buildResponse = await fetch(
            `${API}/api/projects/${projectId}/index`,
            { method: "POST" }
          );

          const buildData = await buildResponse.json();

          if (!buildResponse.ok) {
            throw new Error(buildData.detail || "Could not index project.");
          }

          // Fetch the updated index after indexing.
          indexResponse = await fetch(
            `${API}/api/projects/${projectId}/index`
          );

          indexData = await indexResponse.json();

          if (!indexResponse.ok) {
            throw new Error(indexData.detail || "Could not refresh project index.");
          }
        }

        const memoryResponse = await fetch(
          `${API}/api/projects/${projectId}/memory`
        );

        const memoryData = await memoryResponse.json();

        if (!memoryResponse.ok) {
          throw new Error(memoryData.detail || "Could not load project memory.");
        }

        if (cancelled) return;

        const counts = indexData.counts ?? {};
        const memories = Array.isArray(memoryData.memories)
          ? memoryData.memories
          : [];

        setWorkspaceIndex({
          functions: Number(counts.function ?? counts.functions ?? 0),
          classes: Number(counts.class ?? counts.classes ?? 0),
          imports: Number(counts.import ?? counts.imports ?? 0),
          relationships: Number(indexData.relationships ?? 0),
          totalEntities: Number(indexData.total_entities ?? 0)
        });

        setWorkspaceMemoryCount(memories.length);

        const latestMemory = memories[0];
        setWorkspaceMemoryPreview(
          latestMemory?.memory_content ??
          latestMemory?.content ??
          ""
        );
      } catch (error) {
        if (!cancelled) {
          console.error("Workspace intelligence loading failed:", error);
          setWorkspaceIndex(null);
          setWorkspaceMemoryCount(0);
          setWorkspaceMemoryPreview("");
        }
      } finally {
        if (!cancelled) {
          setLoadingWorkspaceIntelligence(false);
        }
      }
    };

    void loadWorkspaceIntelligence();

    return () => {
      cancelled = true;
    };
  }, [projectId]);

  const openSavedProject = async (project: SavedProject) => {
    setProjectError("");

    try {
      const response = await fetch(`${API}/projects/${project.id}/files`);
      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || "Could not load this saved project.");
      }

      const files: ProjectFile[] = data.files ?? [];

      setProjectId(project.id);
      setLiveFindings(null);
      setAccepted([]);
      setSelectedFinding(0);
      setProjectName(project.project_name);
      setIntent(project.description?.trim() || DEFAULT_INTENT);
      setProjectTree(buildTree(files));
      setExpanded(files.map(item => item.path.split("/")[0]));
      await loadSavedProjects();
      setActiveFile("Select a file");
      setActivePath("");
      setCode("# Select a file from the project sidebar to view its contents.");
      setLanguage("python");
      setShowProjectList(false);
      setActiveNav("Workspace");
      notify(`Loaded ${project.project_name} · ${files.length} files.`);
    } catch (error) {
      const message =
        error instanceof Error ? error.message : "Could not load saved project.";
      setProjectError(message);
      notify(message);
    }
  };

  const toggleFolder = (path: string) => {
    setExpanded(prev =>
      prev.includes(path)
        ? prev.filter(item => item !== path)
        : [...prev, path]
    );
  };

  const uploadProject = async (file?: File) => {
    if (!file) return;

    if (!file.name.toLowerCase().endsWith(".zip")) {
      notify("Please select a ZIP file.");
      return;
    }

    setUploading(true);
    setProjectError("");

    try {
      const formData = new FormData();
      formData.append("file", file);

      const response = await fetch(`${API}/upload-project-zip`, {
        method: "POST",
        body: formData
      });

      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || "Project upload failed.");
      }

      const newProjectId = data.project_id;

      if (!newProjectId) {
        throw new Error("Backend did not return a project ID.");
      }

      const filesResponse = await fetch(
        `${API}/projects/${newProjectId}/files`
      );

      const filesData = await filesResponse.json();

      if (!filesResponse.ok) {
        throw new Error(filesData.detail || "Could not load project files.");
      }

      const files: ProjectFile[] = filesData.files ?? [];

      setProjectId(newProjectId);
      setLiveFindings(null);
      setAccepted([]);
      setSelectedFinding(0);
      setProjectName(data.project_name || file.name.replace(/\.zip$/i, ""));
      setIntent(DEFAULT_INTENT);
      // Give each newly uploaded project its own starting intent rather than
      // carrying over the previous project's intent.
      await fetch(`${API}/api/projects/${newProjectId}/intent`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ intent: DEFAULT_INTENT })
      });
      setProjectTree(buildTree(files));
      setExpanded(files.map(item => item.path.split("/")[0]));
      setActiveFile("Select a file");
      setActivePath("");
      setCode("# Select a file from the project sidebar to view its contents.");
      setLanguage("python");

      await loadSavedProjects();

      notify(`Project uploaded successfully · ${files.length} files found.`);
    } catch (error) {
      const message =
        error instanceof Error ? error.message : "Upload failed.";

      setProjectError(message);
      notify(message);
    } finally {
      setUploading(false);

      if (fileInputRef.current) {
        fileInputRef.current.value = "";
      }
    }
  };

  const openProjectFile = async (file: TreeNode) => {
    if (!projectId) return;

    setLoadingFile(true);
    setActiveFile(file.name);
    setActivePath(file.path);
    setLanguage(getLanguage(file.name));

    try {
      const response = await fetch(
        `${API}/projects/${projectId}/file?path=${encodeURIComponent(file.path)}`
      );

      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || "Could not read this file.");
      }

      setCode(data.content ?? "");
      lastAutoSnapshotRef.current = data.content ?? "";
    } catch (error) {
      const message =
        error instanceof Error ? error.message : "Could not read file.";

      setCode(`# Error loading file:\n# ${message}`);
      notify(message);
    } finally {
      setLoadingFile(false);
    }
  };

  const saveIntent = async () => {
    if (!projectId) {
      setIntentEditing(false);
      notify("Intent updated for this session. Upload a project to save it permanently.");
      return;
    }

    setSavingIntent(true);
    try {
      const response = await fetch(`${API}/api/projects/${projectId}/intent`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ intent })
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Could not save project intent.");
      setIntent(data.intent ?? intent);
      setIntentEditing(false);
      await loadSavedProjects();
      notify("Project intent saved.");
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not save project intent.");
    } finally {
      setSavingIntent(false);
    }
  };

  const runAnalysis = async () => {
    if (!projectId) {
      notify("Please upload a project ZIP first.");
      return;
    }

    setAnalyzing(true);
    setProjectError("");

    try {
      const response = await fetch(
        `${API}/api/projects/${projectId}/run-analysis`,
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json"
          },
          body: JSON.stringify({ intent })
        }
      );

      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || "Analysis failed.");
      }

      if (!Array.isArray(data.findings)) {
        throw new Error("Invalid analysis response: findings list is missing.");
      }

      const results: Finding[] = data.findings.map(
        (item: any, index: number) => {
          const intentInformation = item.intent_reason
            ? `\n\nIntent relevance: ${item.intent_relevance ?? "Relevant"}.\n${item.intent_reason}`
            : "";
          const datasetReferences = Array.isArray(item.related_dataset_examples)
            ? item.related_dataset_examples
            : [];
          const datasetInformation = datasetReferences.length
            ? "\n\nRelated dataset examples (keyword matches; not verified):\n" +
              datasetReferences.map((reference: any) =>
                `• ${reference.dataset_name}${reference.issue_type ? ` · ${reference.issue_type}` : ""}${reference.source_path ? ` · ${reference.source_path}` : ""}`
              ).join("\n")
            : "";

          return {
            id: index + 1,
            severity:
              ["critical", "high"].includes(
                String(item.severity ?? "").toLowerCase()
              )
                ? "High"
                : String(item.severity ?? "").toLowerCase() === "medium"
                  ? "Medium"
                  : "Low",
            riskScore: Math.max(1, Math.min(99, Number(item.risk_score ?? (String(item.severity ?? "").toLowerCase() === "high" ? 82 : String(item.severity ?? "").toLowerCase() === "medium" ? 58 : 32)) || 0)),
            riskBand: item.risk_band ?? "Review",
            title: item.title ?? "Untitled finding",
            detail:
              `${item.description ?? "No description provided."}\\n\\n` +
              `Recommendation: ${item.recommendation ?? "No recommendation provided."}` +
              (item.related_files?.length
                ? `\\n\\nPossible related files (shared identifiers): ${item.related_files.join(", ")}`
                : "") +
              (item.ml_prediction
                ? `\\n\\nML severity estimate: ${item.ml_prediction.predicted_severity} (${item.ml_prediction.confidence}% model confidence).`
                : "\\n\\nML severity model unavailable; static rules were used.") +
              intentInformation + datasetInformation,
            file: item.file_path ?? "Unknown file",
            line: Number(item.line_number) || 0,
            category: item.category ?? "General"
          };
        }
      );

      setLiveFindings(results);
      setAccepted([]);
      setSelectedFinding(results[0]?.id ?? 0);

      const mlMessage = data.ml_model?.available
        ? `ML severity model active (${data.ml_model.training_examples} labelled examples)`
        : "static-analysis fallback active";
      notify(
        `Analysis completed · ${results.length} findings · ${data.analyzed_files ?? 0} project files · 8-line batches · ${mlMessage}.`
      );
    } catch (error) {
      notify(error instanceof Error ? error.message : "Analysis failed.");
    } finally {
      setAnalyzing(false);
    }
  };

  const saveActiveProjectFile = async (contentToSave: string) => {
    if (!projectId || !activePath) {
      throw new Error("Open a file from an uploaded project before using automatic analysis.");
    }
    const response = await fetch(
      `${API}/projects/${projectId}/file?path=${encodeURIComponent(activePath)}`,
      {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ content: contentToSave })
      }
    );
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || "Could not save edited file.");
  };

  const handleEditorChange = (nextCode: string) => {
    setCode(nextCode);
    if (!projectId || !activePath) {
      setAutoAnalysisStatus("Open a file from an uploaded project to enable auto-analysis");
      return;
    }

    // Count actual newline-separated changed lines. The previous implementation
    // split on the two literal characters \\ and n, so it usually counted one line.
    const before = String(lastAutoSnapshotRef.current ?? "").replace(/\r\n/g, "\n").split("\n");
    const after = nextCode.replace(/\r\n/g, "\n").split("\n");
    const maxLines = Math.max(before.length, after.length);
    let changedLines = 0;
    for (let i = 0; i < maxLines; i++) {
      if ((before[i] ?? "") !== (after[i] ?? "")) changedLines++;
    }

    if (changedLines >= 5) {
      if (autoAnalysisTimerRef.current) clearTimeout(autoAnalysisTimerRef.current);
      setAutoAnalysisStatus(`Change detected · ${changedLines} lines · analysing after pause…`);
      const codeToAnalyse = nextCode;
      autoAnalysisTimerRef.current = setTimeout(async () => {
        try {
          setAutoAnalysisStatus("Saving edits and analysing…");
          await saveActiveProjectFile(codeToAnalyse);
          lastAutoSnapshotRef.current = codeToAnalyse;
          await runAnalysis();
          setAutoAnalysisStatus("Auto-analysis complete");
        } catch (error) {
          setAutoAnalysisStatus("Auto-analysis failed · check backend");
          notify(error instanceof Error ? error.message : "Automatic analysis failed.");
        }
      }, 1400);
    } else {
      setAutoAnalysisStatus(`Editing · ${changedLines}/5 changed lines needed`);
    }
  };

  useEffect(() => {
    lastAutoSnapshotRef.current = code;
    if (autoAnalysisTimerRef.current) clearTimeout(autoAnalysisTimerRef.current);
    return () => {
      if (autoAnalysisTimerRef.current) clearTimeout(autoAnalysisTimerRef.current);
    };
  }, [activePath, projectId]);

  const generateAlternatives = async () => {
    if (!projectId || !selected) {
      notify("Open a project and select a detected risk first.");
      return;
    }

    setGeneratingAlternatives(true);
    setAlternatives([]);

    try {
      const response = await fetch(
        `${API}/api/projects/${projectId}/alternatives`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            title: selected.title,
            category: selected.category,
            description: selected.detail,
            file_path: selected.file,
            line_number: selected.line,
            intent
          })
        }
      );

      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || "Could not generate alternatives.");
      }

      if (!Array.isArray(data.alternatives)) {
        throw new Error("Invalid alternatives response.");
      }

      setAlternatives(data.alternatives);
      notify(`Generated ${data.alternatives.length} alternative(s).`);
    } catch (error) {
      notify(error instanceof Error ? error.message : "Alternative generation failed.");
    } finally {
      setGeneratingAlternatives(false);
    }
  };

  const copyAlternative = async (value: string) => {
    try {
      await navigator.clipboard.writeText(value);
      notify("Suggested code copied.");
    } catch {
      notify("Could not copy code. Select and copy it manually.");
    }
  };

  const testBackend = async () => {
    try {
      const response = await fetch(`${API}/`);
      const data = await response.json();
      setBackendStatus(response.ok ? "online" : "offline");
      notify(data.message || "Backend connected.");
    } catch {
      setBackendStatus("offline");
      notify("Backend connection failed. Check whether FastAPI is running.");
    }
  };

  const renderTree = (nodes: TreeNode[], depth = 0): ReactNode =>
    nodes.map(node => {
      const isExpanded = expanded.includes(node.path);
      const isSelected = activePath === node.path;

      if (node.type === "folder") {
        return (
          <div key={node.path}>
            <button
              className="tree-row folder-row"
              style={{ paddingLeft: `${10 + depth * 14}px` }}
              onClick={() => toggleFolder(node.path)}
            >
              {isExpanded ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
              {isExpanded ? <FolderOpen size={15} /> : <Folder size={15} />}
              {node.name}
            </button>

            {isExpanded && renderTree(node.children, depth + 1)}
          </div>
        );
      }

      return (
        <button
          key={node.path}
          className={`tree-row child ${isSelected ? "selected" : ""}`}
          style={{ paddingLeft: `${25 + depth * 14}px` }}
          onClick={() => openProjectFile(node)}
        >
          {node.name.endsWith(".json")
            ? <FileJson size={14} />
            : <FileCode2 size={14} />}
          {node.name}
        </button>
      );
    });

  const renderDemoTree = () =>
    demoFiles.map(file =>
      file.type === "folder" ? (
        <div key={file.name}>
          <button
            className="tree-row folder-row"
            onClick={() => toggleFolder(file.name)}
          >
            {expanded.includes(file.name)
              ? <ChevronDown size={14} />
              : <ChevronRight size={14} />}
            <FolderOpen size={15} />
            {file.name}
          </button>

          {expanded.includes(file.name) &&
            file.children?.map(child => (
              <button
                key={child}
                className={`tree-row child ${activeFile === child ? "selected" : ""}`}
                onClick={() => {
                  setActiveFile(child);
                  setActivePath("");
                  setLanguage("python");
                  setCode(
                    child === "users.py"
                      ? initialCode
                      : `# ${child}\n\n# This is sample preview content. Upload a ZIP project to view real files.`
                  );
                }}
              >
                <FileCode2 size={14} />
                {child}
              </button>
            ))}
        </div>
      ) : (
        <button
          key={file.name}
          className="tree-row"
          onClick={() => {
            setActiveFile(file.name);
            setActivePath("");
            setLanguage(getLanguage(file.name));
            setCode(`# ${file.name}\n\n# Sample preview file.`);
          }}
        >
          <FileJson size={14} />
          {file.name}
        </button>
      )
    );

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark"><Sparkles size={18} /></div>
          <div>
            <b>Predictive<span>AI</span></b>
            <small>CODE INTELLIGENCE</small>
          </div>
        </div>

        <button
          className="project-switch"
          onClick={() => {
            setShowProjectList(!showProjectList);
            void loadSavedProjects();
          }}
        >
          <div className="project-icon"><Code2 size={16} /></div>
          <div className="project-name">
            <b>{projectName}</b>
            <small>{projectId ? "Saved project" : "Sample Python project"}</small>
          </div>
          <ChevronDown size={15} />
        </button>

        {showProjectList && (
          <div className="file-tree">
            <div className="demo-note">
              {loadingProjects ? "Loading saved projects..." : "SAVED PROJECTS"}
            </div>
            {savedProjects.map(project => (
              <button
                key={project.id}
                className={`tree-row ${project.id === projectId ? "selected" : ""}`}
                onClick={() => openSavedProject(project)}
              >
                <Folder size={14} />
                <span>{project.project_name}</span>
                <small>{project.total_files}</small>
              </button>
            ))}
            {!loadingProjects && savedProjects.length === 0 && (
              <div className="demo-note">No saved projects yet. Upload a ZIP file.</div>
            )}
          </div>
        )}

        <div className="auth-user-strip">
          <div><strong>{currentUser.name}</strong><small>{currentUser.role === "admin" ? "Administrator" : "Developer"}</small></div>
          <button onClick={onLogout} title="Sign out">Sign out</button>
        </div>

        <div className="side-label">WORKSPACE</div>

        <nav>
          {[
            { label: "Workspace", icon: LayoutDashboard },
            { label: "Project memory", icon: GitBranch },
            { label: "Risk history", icon: Activity },
            ...(currentUser.role === "admin" ? [{ label: "Dataset Manager", icon: Folder }] : [])
          ].map(item => (
            <button
              key={item.label}
              className={`nav-item ${activeNav === item.label ? "active" : ""}`}
              onClick={() => setActiveNav(item.label)}
            >
              <item.icon size={17} />
              {item.label}
              {item.label === "Risk history" && (
                <span className="nav-count">3</span>
              )}
            </button>
          ))}
        </nav>

        <div className="side-label files-label">
          PROJECT FILES
          <button
            title="Upload project ZIP"
            onClick={() => fileInputRef.current?.click()}
            disabled={uploading}
          >
            <Plus size={14} />
          </button>
        </div>

        <input
          ref={fileInputRef}
          type="file"
          accept=".zip,application/zip"
          style={{ display: "none" }}
          onChange={event => uploadProject(event.target.files?.[0])}
        />

        <div className="file-tree">
          {uploading && <div className="demo-note">Uploading project...</div>}

          {projectTree
            ? renderTree(projectTree)
            : renderDemoTree()}

          {projectError && (
            <div className="demo-note">{projectError}</div>
          )}

          {projectTree && projectTree.length === 0 && (
            <div className="demo-note">No readable files found.</div>
          )}
        </div>

        <div className="sidebar-bottom">
          <div className="usage-card">
            <div className="usage-top">
              <span>Backend status</span>
              <span className={backendStatus === "online" ? "online-dot" : "offline-dot"}>
                ● {backendStatus === "online" ? "Connected" : backendStatus === "checking" ? "Checking" : "Offline"}
              </span>
            </div>
            <div className="usage-line"><span /></div>
            <small>
              {projectId ? "Project loaded from backend" : "Waiting for project upload"}
            </small>
          </div>

          <button
            className="nav-item"
            onClick={() => notify("Settings will be added in a later milestone.")}
          >
            <Settings2 size={17} />Settings
          </button>

          <div className="profile">
            <div className="avatar">D</div>
            <div>
              <b>Developer</b>
              <small>Local workspace</small>
            </div>
            <ChevronDown size={15} />
          </div>
        </div>
      </aside>

      <main className="main-area">
        <header className="topbar">
          <div className="breadcrumbs">
            <span>Projects</span>
            <ChevronRight size={14} />
            <b>{projectName}</b>
            <ChevronRight size={14} />
            <span>{activeFile}</span>
          </div>

          <div className="top-actions">
            <div className="status-pill">
              <span />
              {projectId ? "Project loaded" : "Demo project"}
            </div>
            <button
              className="icon-btn"
              title="Notifications"
              onClick={() => notify("You're all caught up.")}
            >
              <Bell size={17} />
            </button>
            <button className="avatar small-avatar">D</button>
          </div>
        </header>

        <div className="page-content">
          {activeNav === "Workspace" ? (
            <>
              <section className="welcome-row">
                <div>
                  <div className="eyebrow">
                    <span className="eyebrow-dot" />
                    PREDICTIVE DEVELOPMENT ENVIRONMENT
                  </div>
                  <h1>Good afternoon, Developer <span>✦</span></h1>
                  <p>Understand your code. Anticipate what comes next.</p>
                </div>

                <button className="primary-btn" onClick={runAnalysis} disabled={analyzing}>
                  <Play size={15} />
                  {analyzing ? "Analyzing..." : "Run analysis"}
                </button>
              </section>

              <section className="intent-card">
                <div className="intent-icon"><Sparkles size={18} /></div>
                <div className="intent-content">
                  <div className="card-heading">
                    <b>Project intent</b>
                    <span className="saved-label"><Check size={12} /> {projectId ? "Saved to project" : "Current session"}</span>
                  </div>
                  <p>{intent}</p>
                </div>
                <button className="subtle-btn" onClick={() => setIntentEditing(true)}>
                  Edit intent
                </button>
              </section>

              <section className="stats-grid">
                <div className="stat-card">
                  <div className="stat-icon purple"><Braces size={17} /></div>
                  <div className="stat-label">Project files</div>
                  <div className="stat-value">
                    {projectTree ? projectTree.length : "1,284"} <small>{projectTree ? "items" : "LOC"}</small>
                  </div>
                  <div className="stat-foot">
                    {projectTree ? "Top-level items loaded" : "Sample project data"}
                  </div>
                </div>

                <div className="stat-card">
                  <div className="stat-icon blue"><GitBranch size={17} /></div>
                  <div className="stat-label">Dependencies tracked</div>
                  <div className="stat-value">
                    {loadingWorkspaceIntelligence
                      ? "..."
                      : workspaceIndex
                        ? workspaceIndex.relationships
                        : "--"}
                  </div>
                  <div className="stat-foot">
                    {workspaceIndex
                      ? "Indexed code relationships"
                      : projectId
                        ? "Waiting for code index"
                        : "Upload a project to index dependencies"}
                  </div>
                </div>

                <div className="stat-card">
                  <div className="stat-icon orange"><ShieldAlert size={17} /></div>
                  <div className="stat-label">Potential risks</div>
                  <div className="stat-value">
                    {findings.length.toString().padStart(2, "0")}
                  </div>
                  <div className="stat-foot">
                    {projectId
                      ? liveFindings === null
                        ? "Analysis not run yet"
                        : "Live static analysis results"
                      : "Sample project findings"}
                  </div>
                </div>

                <div className="stat-card">
                  <div className="stat-icon green"><Activity size={17} /></div>
                  <div className="stat-label">Last analysis</div>
                  <div className="stat-value">
                    {liveFindings === null ? "--" : "Done"}
                  </div>
                  <div className="stat-foot">
                    {liveFindings === null
                      ? "Analysis not run yet"
                      : "Latest static analysis completed"}
                  </div>
                </div>
              </section>

              <section className="workspace-grid">
                <div className="editor-card panel">
                  <div className="panel-header editor-header">
                    <div className="file-tab">
                      <FileCode2 size={15} />
                      {activeFile}
                      {loadingFile && <span>Loading...</span>}
                      <span className="unsaved-dot" />
                    </div>

                    <div className="editor-tools">
                      <span className="language-tag">{language.toUpperCase()}</span>
                      <button
                        className="icon-btn tiny"
                        title="Editor options"
                        onClick={() => notify("Editor settings are coming soon.")}
                      >
                        <Settings2 size={15} />
                      </button>
                    </div>
                  </div>

                  <div className="editor-wrap">
                    <Editor
                      height="100%"
                      language={language}
                      theme="vs-dark"
                      value={code}
                      onChange={value => handleEditorChange(value ?? "")}
                      options={{
                        minimap: { enabled: false },
                        fontSize: 13,
                        fontFamily: "'JetBrains Mono', monospace",
                        lineNumbers: "on",
                        scrollBeyondLastLine: false,
                        automaticLayout: true,
                        padding: { top: 16 },
                        roundedSelection: false,
                        wordWrap: "on",
                        tabSize: 4
                      }}
                    />
                  </div>

                  <div className="editor-footer">
                    <div>
                      <span className="green-dot" />
                      {projectId ? "Uploaded project file" : "Sample code"}
                      <span className="footer-divider">|</span>
                      Batch: 5–10 lines · {autoAnalysisStatus}
                    </div>
                    <div>UTF-8 <span className="footer-divider">|</span> {language}</div>
                  </div>
                </div>

                <div className="analysis-card panel">
                  <div className="panel-header">
                    <div className="panel-title">
                      <div className="mini-ai"><Bot size={16} /></div>
                      <div>
                        <b>AI insights</b>
                        <small>
                          {projectId
                            ? liveFindings === null
                              ? "Waiting for analysis"
                              : "Static analysis results"
                            : "Demo predictions"}
                        </small>
                      </div>
                    </div>

                    <button className="more-btn" onClick={() => setShowAll(!showAll)}>
                      {showAll ? "Less" : "View all"} <ArrowUpRight size={14} />
                    </button>
                  </div>

                  <div className="analysis-tabs">
                    {["Predictions", "Alternatives"].map(t => (
                      <button
                        key={t}
                        className={tab === t ? "active" : ""}
                        onClick={() => setTab(t)}
                      >
                        {t}
                      </button>
                    ))}
                  </div>

                  {tab === "Predictions" ? (
                    <div className="finding-list">
                      {(showAll ? findings : findings.slice(0, 3)).map(f => (
                        <button
                          key={f.id}
                          className={`finding ${selectedFinding === f.id ? "selected" : ""}`}
                          onClick={() => setSelectedFinding(f.id)}
                        >
                          <div className={`severity-dot ${f.severity.toLowerCase()}`} />
                          <div className="finding-main">
                            <div className="finding-title">{f.title}</div>
                            <div className="finding-meta">
                              {f.category} <span>·</span> {f.file}:{f.line}
                            </div>
                          </div>
                          <span className="finding-risk-score" title="Heuristic risk prioritisation score">{f.riskScore}% risk</span>
                          <ChevronRight size={15} />
                        </button>
                      ))}

                      {findings.length === 0 && (
                        <div className="empty-state">
                          <ShieldCheck size={24} />
                          {projectId && liveFindings === null
                            ? "Run analysis to detect risks."
                            : allFindings.length === 0 && projectId
                              ? "No risks detected in this analysis."
                              : "All visible findings addressed."}
                        </div>
                      )}
                    </div>
                  ) : (
                    <div className="alternative-box">
                      <div className="alternative-heading"><Sparkles size={15} /> Alternative solutions</div>
                      {!projectId ? (
                        <>
                          <b>Open an uploaded project to generate alternatives</b>
                          <p>Select a detected risk, then request alternative approaches. Your files will not be changed.</p>
                        </>
                      ) : !selected ? (
                        <p>Run analysis and select a detected risk first.</p>
                      ) : (
                        <>
                          <b>{selected.title}</b>
                          <p>Generate alternative approaches for this finding. Nothing will be written to your project automatically.</p>
                          <button className="primary-btn" onClick={generateAlternatives} disabled={generatingAlternatives}>
                            <Sparkles size={14} />
                            {generatingAlternatives ? "Generating..." : "Generate alternatives"}
                          </button>
                          {alternatives.length > 0 && (
                            <div className="alternatives-results">
                              {alternatives.map((alternative, index) => (
                                <section className="alternative-result" key={alternative.id}>
                                  <b>{index + 1}. {alternative.title}</b>
                                  <p>{alternative.approach}</p>
                                  <pre>{alternative.code}</pre>
                                  <button className="outline-btn" onClick={() => copyAlternative(alternative.code)}>
                                    Copy suggested code
                                  </button>
                                  <div className="alternative-points">
                                    <b>Benefits</b>
                                    <ul>{alternative.benefits.map((x, i) => <li key={`b-${i}`}>{x}</li>)}</ul>
                                    <b>Trade-offs</b>
                                    <ul>{alternative.tradeoffs.map((x, i) => <li key={`t-${i}`}>{x}</li>)}</ul>
                                    <b>Expected risk reduction</b>
                                    <p>{alternative.risk_reduction}</p>
                                  </div>
                                </section>
                              ))}
                              <small>Rule-based suggestions. Review and test before applying.</small>
                            </div>
                          )}
                        </>
                      )}
                    </div>
                  )}

                  {selected && tab === "Predictions" && (
                    <div className="finding-detail">
                      <div className="detail-top">
                        <span className={`severity-label ${selected.severity.toLowerCase()}`}>
                          {selected.riskScore}% estimated risk
                        </span>
                        <span className="detail-category">{selected.category}</span>
                      </div>

                      <h3>{selected.title}</h3>
                      <div className="risk-meter" aria-label={`Estimated risk score ${selected.riskScore} percent`}>
                        <div className="risk-meter-fill" style={{ width: `${selected.riskScore}%` }} />
                      </div>
                      <small className="risk-score-note">Heuristic prioritisation score, not a probability of failure.</small>
                      <p>{selected.detail}</p>

                      <div className="impact-row">
                        <span><FileCode2 size={13} /> {selected.file}</span>
                        <span><Code2 size={13} /> Line {selected.line}</span>
                      </div>

                      <div className="detail-actions">
                        <button
                          className="outline-btn"
                          onClick={() => {
                            window.alert(
                              `RISK EXPLANATION\n\n` +
                              `Finding: ${selected.title}\n` +
                              `Severity: ${selected.severity}\n` +
                              `Category: ${selected.category}\n\n` +
                              `Why it matters:\n${selected.detail}\n\n` +
                              `Location: ${selected.file}, Line ${selected.line}`
                            );
                          }}
                        >
                          Explain risk
                        </button>
                        <button
                          className="accept-btn"
                          onClick={() => {
                            setAccepted(prev =>
                              prev.includes(selected.id)
                                ? prev
                                : [...prev, selected.id]
                            );
                            notify("Finding marked as addressed.");
                          }}
                        >
                          <Check size={14} /> Mark addressed
                        </button>
                      </div>
                    </div>
                  )}

                  <div className="analysis-footer">
                    <span>
                      <span className="pulse-dot" />
                      {projectId ? "Live static analysis" : "Demo findings"}
                    </span>
                    <span>
                      {projectId
                        ? liveFindings === null
                          ? "Analysis not run"
                          : "Project-aware hybrid engine"
                        : "Sample data"}
                    </span>
                  </div>
                </div>
              </section>

              <section className="bottom-grid">
                <div className="panel batch-panel">
                  <div className="panel-header">
                    <div className="panel-title">
                      <div className="small-icon"><Clock3 size={15} /></div>
                      <div>
                        <b>Analysis pipeline</b>
                        <small>8-line batches · project-wide context</small>
                      </div>
                    </div>
                    <span className="live-tag">PREVIEW</span>
                  </div>

                  <div className="pipeline">
                    <div className="pipeline-step done">
                      <div className="pipeline-check"><Check size={12} /></div>
                      <div>
                        <b>Project uploaded</b>
                        <small>{projectId ? "Project files loaded" : "Waiting for project upload"}</small>
                      </div>
                      <span>{projectId ? "Done" : "Pending"}</span>
                    </div>

                    <div className="pipeline-step done">
                      <div className="pipeline-check"><Check size={12} /></div>
                      <div>
                        <b>File browser connected</b>
                        <small>Read files from backend</small>
                      </div>
                      <span>{projectId ? "Done" : "Pending"}</span>
                    </div>

                    <div className={`pipeline-step ${analyzing ? "working" : ""}`}>
                      <div className="pipeline-check">
                        {analyzing ? <span className="spinner" /> : <Check size={12} />}
                      </div>
                      <div>
                        <b>Static risk analysis</b>
                        <small>Python AST and pattern-based checks</small>
                      </div>
                      <span>{liveFindings === null ? "Pending" : "Done"}</span>
                    </div>
                  </div>
                </div>

                <div className="panel memory-panel">
                  <div className="panel-header">
                    <div className="panel-title">
                      <div className="small-icon"><GitBranch size={15} /></div>
                      <div>
                        <b>Project memory</b>
                        <small>Code relationships</small>
                      </div>
                    </div>
                    <button className="more-btn" onClick={() => setActiveNav("Project memory")}>
                      Explore <ArrowUpRight size={14} />
                    </button>
                  </div>

                  <div className="memory-metrics">
                    <div>
                      <b>{loadingWorkspaceIntelligence ? "..." : workspaceIndex?.functions ?? "--"}</b>
                      <span>Functions</span>
                    </div>
                    <div>
                      <b>{loadingWorkspaceIntelligence ? "..." : workspaceIndex?.classes ?? "--"}</b>
                      <span>Classes</span>
                    </div>
                    <div>
                      <b>{loadingWorkspaceIntelligence ? "..." : workspaceIndex?.imports ?? "--"}</b>
                      <span>Imports</span>
                    </div>
                    <div>
                      <b>{loadingWorkspaceIntelligence ? "..." : workspaceIndex?.relationships ?? "--"}</b>
                      <span>Links</span>
                    </div>
                  </div>

                  <div className="memory-note">
                    <div className="green-dot" />
                    {!projectId
                      ? "Waiting for project"
                      : loadingWorkspaceIntelligence
                        ? "Loading project intelligence..."
                        : workspaceIndex
                          ? `${workspaceMemoryCount} memory entries · Code index ready`
                          : "Project intelligence unavailable"}
                  </div>

                  {workspaceMemoryPreview && (
                    <div className="memory-note">
                      {workspaceMemoryPreview.length > 110
                        ? `${workspaceMemoryPreview.slice(0, 110)}...`
                        : workspaceMemoryPreview}
                    </div>
                  )}
                </div>
              </section>
            </>
          ) : activeNav === "Project memory" ? (
            <ProjectIntelligence projectId={projectId} />
          ) : activeNav === "Dataset Manager" ? (
            <DatasetManager />
          ) : (
            <section className="placeholder-page">
              <div className="page-icon"><Activity size={24} /></div>
              <h1>Risk history</h1>
              <p>Saved analysis runs and their findings for the selected project.</p>
              {!projectId ? (
                <div className="empty-state">Upload or select a saved project to view its risk history.</div>
              ) : riskHistoryLoading ? (
                <div className="empty-state">Loading saved analysis history...</div>
              ) : riskHistoryError ? (
                <div className="empty-state">{riskHistoryError}</div>
              ) : riskHistoryRuns.length === 0 ? (
                <div className="empty-state">No saved analyses yet. Run analysis from the Workspace.</div>
              ) : (
                <div className="risk-history-list">
                  {riskHistoryRuns.map(run => (
                    <article className="risk-history-run" key={run.id}>
                      <div className="risk-history-heading">
                        <div>
                          <b>{new Date(run.created_at).toLocaleString()}</b>
                          <small>{run.total_findings} finding(s) · {run.analysis_status}</small>
                        </div>
                        <span className="history-status">Saved</span>
                      </div>
                      {run.intent && <p className="risk-history-intent">Intent: {run.intent}</p>}
                      {run.findings.length === 0 ? (
                        <div className="empty-state">No risks were detected in this run.</div>
                      ) : run.findings.map(f => (
                        <div className="history-row" key={f.id}>
                          <span className={`severity-dot ${String(f.severity).toLowerCase()}`} />
                          <div>
                            <b>{f.title}</b>
                            <small>{f.file_path || "Unknown file"}{f.line_number ? `:${f.line_number}` : ""} · {f.category}</small>
                          </div>
                          <span className="history-status">{f.is_verified ? "Verified" : String(f.severity).toUpperCase()}</span>
                        </div>
                      ))}
                    </article>
                  ))}
                </div>
              )}
            </section>
          )}
        </div>

        <footer className="bottom-bar">
          <div><span className="green-dot" /> Local workspace</div>
          <div>
            <span>PredictiveAI v0.2</span>
            <span className="footer-divider">·</span>
            <span>{language} mode</span>
            <span className="footer-divider">·</span>
            <span><CircleHelp size={13} /> Help</span>
          </div>
          <button onClick={testBackend}>Test Backend</button>
        </footer>
      </main>

      {intentEditing && (
        <div className="modal-backdrop" onClick={() => setIntentEditing(false)}>
          <div className="modal" onClick={event => event.stopPropagation()}>
            <div className="modal-title">
              <div><Sparkles size={18} /><b>Project intent</b></div>
              <button className="icon-btn" onClick={() => setIntentEditing(false)}>×</button>
            </div>
            <p>Describe what this project should achieve. The analysis engine can use this as context when evaluating code.</p>
            <textarea
              value={intent}
              onChange={event => setIntent(event.target.value)}
              rows={5}
            />
            <div className="modal-actions">
              <button className="outline-btn" onClick={() => setIntentEditing(false)}>
                Cancel
              </button>
              <button
                className="primary-btn"
                onClick={() => void saveIntent()}
                disabled={savingIntent}
              >
                {savingIntent ? "Saving..." : "Save intent"}
              </button>
            </div>
          </div>
        </div>
      )}

      {toast && <div className="toast"><Check size={15} />{toast}</div>}
    </div>
  );
}

export default App;
