const vscode = require('vscode');

exports.activate = context => {
  for (const [command, args] of [['start', []], ['stats', ['--stats']]]) {
    context.subscriptions.push(vscode.commands.registerCommand('taskshift.' + command, async () => {
      const folders = vscode.workspace.workspaceFolders;
      const folder = folders?.length > 1 ? await vscode.window.showWorkspaceFolderPick() : folders?.[0];
      if (!folder) return vscode.window.showInformationMessage('Open or select a trusted project folder first.');
      const task = new vscode.Task({type: 'taskshift', command}, folder, 'Taskshift ' + command,
        'Taskshift', new vscode.ProcessExecution('taskshift', args, {cwd: folder.uri.fsPath}));
      task.presentationOptions = {focus: true, reveal: vscode.TaskRevealKind.Always};
      await vscode.tasks.executeTask(task);
    }));
  }
};
