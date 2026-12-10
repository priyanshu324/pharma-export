// Runs inside the db-tools container (mongosh --nodb). Idempotent: safe to run again.
//   1. initiates the single-node replica set rs0 (member host "mongo:27017", the service name on the private network)
//   2. creates or updates the least-privilege role pharmaApp from the application's own definition
//      (`python -m app.cli db-role`, passed in ROLE_FILE)
//   3. creates the three users, or resets their roles and passwords to the values in /run/mongo:
//        pharma_app    - the API and worker: only the pharmaApp role (audit log append-only)
//        pharma_maint  - schema setup (init-db): readWrite + dbAdmin on the application database
//        pharma_backup - mongodump: read on the application database
// Passwords are read from files and never printed.
const fs = require('fs');
// SECRET_DIR and MONGO_HOST exist only so the script can be rehearsed outside Docker; the defaults are the server's.
const secretDir = process.env.SECRET_DIR || '/run/mongo';
const host = process.env.MONGO_HOST || 'mongo:27017';
const secret = (name) => fs.readFileSync(secretDir + '/' + name, 'utf8').trim();
const dbName = process.env.MONGODB_DB;
if (!dbName) throw new Error('MONGODB_DB is not set');

const conn = new Mongo('mongodb://' + host + '/?directConnection=true');
const admin = conn.getDB('admin');
admin.auth(secret('root-username'), secret('root-password'));

// mongosh raises (rather than returns) command errors, including NotYetInitialized on a fresh server.
let status;
try {
  status = admin.runCommand({ replSetGetStatus: 1 });
} catch (e) {
  status = { ok: 0, code: e.code, errmsg: e.message };
}
if (status.ok === 1) {
  if (status.set !== 'rs0') throw new Error('replica set name is ' + status.set + ', expected rs0');
  print('Replica set rs0 already initiated.');
} else if (status.code === 94 /* NotYetInitialized */) {
  const r = admin.runCommand({ replSetInitiate: { _id: 'rs0', members: [{ _id: 0, host: host }] } });
  if (r.ok !== 1) throw new Error('replSetInitiate failed: ' + JSON.stringify(r));
  print('Replica set rs0 initiated.');
} else {
  throw new Error('replSetGetStatus failed: ' + JSON.stringify(status));
}
for (let i = 0; !admin.runCommand({ hello: 1 }).isWritablePrimary; i++) {
  if (i > 60) throw new Error('this node did not become PRIMARY within 60 s');
  sleep(1000);
}
print('This node is PRIMARY.');

const roleCmd = JSON.parse(fs.readFileSync(process.env.ROLE_FILE, 'utf8'));
if (roleCmd.createRole !== 'pharmaApp') throw new Error('unexpected role definition');
if (admin.getRole('pharmaApp')) {
  admin.runCommand({ updateRole: 'pharmaApp', privileges: roleCmd.privileges, roles: roleCmd.roles });
  print('Role pharmaApp updated (' + roleCmd.privileges.length + ' privileges).');
} else {
  const r = admin.runCommand(roleCmd);
  if (r.ok !== 1) throw new Error('createRole failed: ' + JSON.stringify(r));
  print('Role pharmaApp created (' + roleCmd.privileges.length + ' privileges).');
}

function ensureUser(user, pwdFile, roles) {
  const pwd = secret(pwdFile);
  if (admin.getUser(user)) {
    admin.updateUser(user, { pwd: pwd, roles: roles });
    print('User ' + user + ' updated.');
  } else {
    admin.createUser({ user: user, pwd: pwd, roles: roles });
    print('User ' + user + ' created.');
  }
}
ensureUser('pharma_app', 'app-password', [{ role: 'pharmaApp', db: 'admin' }]);
ensureUser('pharma_maint', 'maint-password', [{ role: 'readWrite', db: dbName }, { role: 'dbAdmin', db: dbName }]);
ensureUser('pharma_backup', 'backup-password', [{ role: 'read', db: dbName }]);

// Transactions need a replica set; prove one commits before the application relies on it.
const session = conn.startSession();
const probe = session.getDatabase(dbName + '_txn_probe').probe;
session.startTransaction();
probe.insertOne({ at: new Date() });
session.commitTransaction();
session.endSession();
conn.getDB(dbName + '_txn_probe').dropDatabase();
print('Multi-document transaction committed (probe database removed).');
