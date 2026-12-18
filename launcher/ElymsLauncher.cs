using System;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;

[assembly: AssemblyTitle("曳尔沐日常助手")]
[assembly: AssemblyDescription("曳尔沐日常助手")]
[assembly: AssemblyProduct("曳尔沐日常助手")]
[assembly: AssemblyCompany("ELYMS 12M")]
[assembly: AssemblyVersion("1.0.0.0")]
[assembly: AssemblyFileVersion("1.0.0.0")]

namespace ElymsDailyReminder
{
    internal static class Program
    {
        private const string AppUserModelId = "Elyms.DailyReminder.App.1";

        [DllImport("shell32.dll", CharSet = CharSet.Unicode)]
        private static extern int SetCurrentProcessExplicitAppUserModelID(string appId);

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern bool SetDllDirectory(string lpPathName);

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern IntPtr LoadLibrary(string lpFileName);

        [DllImport("kernel32.dll", CharSet = CharSet.Ansi, SetLastError = true)]
        private static extern IntPtr GetProcAddress(IntPtr hModule, string procName);

        [DllImport("user32.dll", CharSet = CharSet.Unicode)]
        private static extern int MessageBoxW(IntPtr hWnd, string text, string caption, uint type);

        [UnmanagedFunctionPointer(CallingConvention.Cdecl)]
        private delegate int PyMainDelegate(int argc, IntPtr[] argv);

        private static string FindPythonDir()
        {
            string[] candidates = new[]
            {
                Environment.GetEnvironmentVariable("ELYMS_PYTHON_HOME"),
                @"D:\python",
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), @"Programs\Python\Python313"),
                @"C:\Python313",
            };

            foreach (string dir in candidates)
            {
                if (!string.IsNullOrEmpty(dir) && File.Exists(Path.Combine(dir, "python313.dll")))
                    return dir;
            }

            string pathEnv = Environment.GetEnvironmentVariable("PATH") ?? string.Empty;
            foreach (string seg in pathEnv.Split(';'))
            {
                string trimmed = seg.Trim().Trim('"');
                if (trimmed.Length > 0 && File.Exists(Path.Combine(trimmed, "python313.dll")))
                    return trimmed;
            }
            return null;
        }

        [STAThread]
        private static int Main(string[] args)
        {
            try
            {
                SetCurrentProcessExplicitAppUserModelID(AppUserModelId);
            }
            catch
            {
                // Ignore on older shells
            }

            string appDir = AppDomain.CurrentDomain.BaseDirectory;
            string scriptPath = Path.Combine(appDir, "app.py");
            if (!File.Exists(scriptPath))
            {
                MessageBoxW(IntPtr.Zero, "找不到主程序脚本：\n" + scriptPath, "曳尔沐日常助手", 0x10);
                return 1;
            }

            string pyDir = FindPythonDir();
            if (string.IsNullOrEmpty(pyDir))
            {
                MessageBoxW(IntPtr.Zero, "未找到 Python 3.13 运行库（python313.dll）。", "曳尔沐日常助手", 0x10);
                return 1;
            }

            Directory.SetCurrentDirectory(appDir);
            Environment.SetEnvironmentVariable("PYTHONHOME", pyDir);
            Environment.SetEnvironmentVariable("PYTHONUTF8", "1");
            Environment.SetEnvironmentVariable("ELYMS_LAUNCHER_EXE", Assembly.GetExecutingAssembly().Location);

            string tclDir = Path.Combine(pyDir, @"tcl\tcl8.6");
            string tkDir = Path.Combine(pyDir, @"tcl\tk8.6");
            if (Directory.Exists(tclDir))
                Environment.SetEnvironmentVariable("TCL_LIBRARY", tclDir);
            if (Directory.Exists(tkDir))
                Environment.SetEnvironmentVariable("TK_LIBRARY", tkDir);

            SetDllDirectory(pyDir);
            string dllPath = Path.Combine(pyDir, "python313.dll");
            IntPtr hMod = LoadLibrary(dllPath);
            if (hMod == IntPtr.Zero)
            {
                MessageBoxW(IntPtr.Zero, "加载 Python 运行库失败：\n" + dllPath, "曳尔沐日常助手", 0x10);
                return 1;
            }

            IntPtr fnPtr = GetProcAddress(hMod, "Py_Main");
            if (fnPtr == IntPtr.Zero)
            {
                MessageBoxW(IntPtr.Zero, "python313.dll 中缺少 Py_Main 入口。", "曳尔沐日常助手", 0x10);
                return 1;
            }

            var pyMain = (PyMainDelegate)Marshal.GetDelegateForFunctionPointer(fnPtr, typeof(PyMainDelegate));

            string[] pyArgs = new string[args.Length + 2];
            pyArgs[0] = Path.Combine(pyDir, "pythonw.exe");
            pyArgs[1] = scriptPath;
            for (int i = 0; i < args.Length; i++)
                pyArgs[i + 2] = args[i];

            IntPtr[] unmanagedArgv = new IntPtr[pyArgs.Length];
            try
            {
                for (int i = 0; i < pyArgs.Length; i++)
                    unmanagedArgv[i] = Marshal.StringToHGlobalUni(pyArgs[i]);

                return pyMain(pyArgs.Length, unmanagedArgv);
            }
            finally
            {
                for (int i = 0; i < unmanagedArgv.Length; i++)
                {
                    if (unmanagedArgv[i] != IntPtr.Zero)
                        Marshal.FreeHGlobal(unmanagedArgv[i]);
                }
            }
        }
    }
}
