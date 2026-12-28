#ifndef JARVIS_PROJECTS_H
#define JARVIS_PROJECTS_H

enum project_index_state {
    PROJECT_INDEX_ABSENT,
    PROJECT_INDEX_VALID,
    PROJECT_INDEX_DAMAGED,
    PROJECT_INDEX_UNSAFE,
    PROJECT_INDEX_UNREADABLE,
    PROJECT_INDEX_NOMEM
};

/* Validate projects.v1 read-only without walking project directories or
 * running Git. Distinguishes an absent index from a valid empty catalog. */
enum project_index_state projects_check_index(void);
int projects(int argc, char **argv);

#endif
