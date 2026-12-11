# PowerShell 7. Secret-bearing request data goes only to the child's stdin.
if (!('ObrPublicationProcess' -as [type])) {
    Add-Type -TypeDefinition @'
using System;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

public static class ObrPublicationProcess {
    public sealed class Result {
        public int ExitCode;
        public string Stdout;
        public string Stderr;
    }

    private static async Task<string> ReadAsync(Stream stream, int limit, CancellationTokenSource stop) {
        try {
            using var output = new MemoryStream();
            var block = new byte[8192];
            while (true) {
                int count = await stream.ReadAsync(block.AsMemory(), stop.Token);
                if (count == 0) return new UTF8Encoding(false, true).GetString(output.ToArray());
                if (output.Length + count > limit) throw new IOException("PUBLICATION_PROCESS_OUTPUT_LIMIT");
                output.Write(block, 0, count);
            }
        } catch { stop.Cancel(); throw; }
    }

    private static async Task WriteAsync(Process process, byte[] input, CancellationTokenSource stop) {
        try {
            await process.StandardInput.BaseStream.WriteAsync(input.AsMemory(), stop.Token);
            await process.StandardInput.BaseStream.FlushAsync(stop.Token);
        } catch { stop.Cancel(); throw; }
        finally { process.StandardInput.Close(); }
    }

    public static Result Run(string executable, string[] arguments, string input,
                             int timeout, int inputLimit, int outputLimit) {
        var bytes = new UTF8Encoding(false, true).GetBytes(input);
        if (bytes.Length > inputLimit) throw new IOException("PUBLICATION_PROCESS_INPUT_LIMIT");

        var start = new ProcessStartInfo(executable) {
            UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true,
            StandardInputEncoding = new UTF8Encoding(false)
        };
        start.Environment.Remove("DOCKER_CONTEXT");
        start.Environment.Remove("DOCKER_HOST");
        foreach (var argument in arguments) start.ArgumentList.Add(argument);

        using var process = Process.Start(start);
        using var stop = new CancellationTokenSource(TimeSpan.FromSeconds(timeout));
        try {
            var stdout = ReadAsync(process.StandardOutput.BaseStream, outputLimit, stop);
            var stderr = ReadAsync(process.StandardError.BaseStream, outputLimit, stop);
            var completion = Task.WhenAll(stdout, stderr, WriteAsync(process, bytes, stop),
                                          process.WaitForExitAsync(stop.Token));
            completion.WaitAsync(stop.Token).GetAwaiter().GetResult();
            return new Result { ExitCode = process.ExitCode, Stdout = stdout.Result, Stderr = stderr.Result };
        } catch {
            if (!process.HasExited) { process.Kill(true); process.WaitForExit(5000); }
            throw new IOException("PUBLICATION_PROCESS_INCOMPLETE");
        } finally { Array.Clear(bytes, 0, bytes.Length); }
    }
}
'@
}

function Invoke-ObrBoundedProcess {
    param(
        [string]$Executable, [string[]]$Arguments, [AllowEmptyString()][string]$InputText = "",
        [ValidateRange(1,600)][int]$TimeoutSeconds = 45,
        [int]$InputLimit = 350000, [int]$OutputLimit = 262145
    )
    $Result = [ObrPublicationProcess]::Run(
        $Executable, $Arguments, $InputText, $TimeoutSeconds, $InputLimit, $OutputLimit
    )
    return @{ exit_code = $Result.ExitCode; stdout = $Result.Stdout; stderr = $Result.Stderr }
}

